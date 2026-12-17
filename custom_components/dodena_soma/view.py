"""Translate the reference dashboard into native panel data, not Lovelace cards."""
from datetime import timedelta,timezone
from . import database as db
from .model_io import load
from .model_engine import number,State
import copy

ARCHIVE_INDEX={'Tiefschlaf':2,'Leichtschlaf':3,'REM-Schlaf':4,'HFV':10,'Ruhepuls':11,'Schlafpuls':12,'Stress':7,'Garmin':19}

def archive_series(name,rows):
    out=[]
    for n in rows:
        v=None
        if name in ('Tiefschlaf','Leichtschlaf','REM-Schlaf','Nicht zugeordnet'):
            total=sum(n[2:5]);scale=min(1,n[1]/total) if total else 1
            v=max(0,n[1]-total)/60 if name=='Nicht zugeordnet' else n[ARCHIVE_INDEX[name]]*scale/60
        elif name=='Laderate':v=n[14]/(n[1]/60) if n[14] is not None and n[1]>0 else None
        elif name in ARCHIVE_INDEX:v=n[ARCHIVE_INDEX[name]]
        if v is not None:out.append([n[0],v,''])
    return out

def chart_series(card,history,nights,now):
    result=[]
    for s in card.get('series',card.get('entities',[])):
        if isinstance(s,str):s={'entity':s}
        key=s['entity'];name=s.get('name',key)
        days=int(str(card.get('graph_span','30d')).rstrip('d')) if 'graph_span' in card else max(1,card.get('hours_to_show',720)//24)
        if key=='sensor.fitness_schlafarchiv':points=archive_series(name,[n for n in nights if n[0]>=(now.date()-timedelta(days=days-1)).isoformat()])
        else:
            from datetime import datetime
            points=[p for p in history.get(key,[]) if datetime.fromisoformat(p[0]).astimezone(now.tzinfo)>=now-timedelta(days=days)]
            if card.get('type') in ('custom:apexcharts-card','statistics-graph') or days>=7:
                daily={}
                for t,v,u in points:
                    date=datetime.fromisoformat(t).astimezone(now.tzinfo).date().isoformat()
                    if card.get('type')=='statistics-graph':daily.setdefault(date,[]).append(v)
                    else:daily[date]=v
                points=[[k,sum(v)/len(v) if isinstance(v,list) else v,''] for k,v in daily.items()]
        result.append({'name':name,'points':points,'color':s.get('color'),'type':s.get('type','line')})
    return result

def make_view(runtime,path,now):
    values=runtime.values;view=next((v for v in load('dashboard') if v['path']==path),None)
    if view is None:raise ValueError('Unbekannte Ansicht.')
    view=copy.deepcopy(view);metrics=set()
    for section in view['sections']:
        for c in section['cards']:
            if c['type']=='sensor':metrics.add(c['entity'])
            if c['type'] in ('history-graph','statistics-graph','custom:apexcharts-card'):
                metrics.update(s['entity'] if isinstance(s,dict) else s for s in c.get('series',c.get('entities',[])))
    history=db.history(runtime.engine,metrics-{'sensor.fitness_schlafarchiv'},(now-timedelta(days=30)).astimezone(timezone.utc).replace(tzinfo=None))
    nights=values.get('sensor.fitness_schlafarchiv',State()).attributes.get('rows',[])
    ctx=runtime.model.context(values,now,runtime.activity_ids)
    for section in view['sections']:
        for c in section['cards']:
            typ=c['type']
            if typ=='markdown':
                try:c['text']=runtime.model.render(c.pop('content'),ctx,raw=True)
                except Exception:c['text']='Daten noch nicht verfügbar.'
            elif typ=='sensor':c['chart']=chart_series({'entities':[{'entity':c['entity'],'name':c.get('name',c['entity'])}],'hours_to_show':c.get('hours_to_show',720)},history,nights,now)
            elif typ in ('history-graph','statistics-graph','custom:apexcharts-card'):c['chart']=chart_series(c,history,nights,now)
    return view
