"""Translate the reference dashboard into native panel data."""
from datetime import datetime, timedelta, timezone
from . import database as db, body
from .model_io import load
from .model_engine import State
from .sampling import daily
import copy

ARCHIVE_INDEX={'Tiefschlaf':2,'Leichtschlaf':3,'REM-Schlaf':4,'HFV':10,'Ruhepuls':11,'Schlafpuls':12,'Stress':7,'Garmin':19}
BODY_METRICS={'input_number.tanita_'+suffix:(key,unit)
              for key,(suffix,unit,_,_) in body.FIELDS.items()}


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


def _date(value, tz):
    return datetime.fromisoformat(value).astimezone(tz)


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat()


def points_for_window(samples,start,now,carry=True):
    start_ts, now_ts = start.timestamp(), now.timestamp()
    points=[p for p in samples if start_ts<=_date(p[0],now.tzinfo).timestamp()<=now_ts]
    prior=[p for p in samples if _date(p[0],now.tzinfo).timestamp()<start_ts]
    if carry and prior and (not points or _date(points[0][0],now.tzinfo).timestamp()>start_ts):
        # Display boundary is an explicitly carried state, not a stored sample.
        points.insert(0,[_iso(start),*prior[-1][1:]])
    return points


def daily_last(samples,start,now):
    values={}
    for t,v,u in points_for_window(samples,start,now,False):
        day=_date(t,now.tzinfo).date().isoformat()
        if v is not None:
            values[day]=[day,v,u]
    return [values.get((start.date()+timedelta(days=i)).isoformat(),
                       [(start.date()+timedelta(days=i)).isoformat(),None,''])
            for i in range((now.date()-start.date()).days+1)]


def daily_mean(samples,start,now,extend=True):
    """Time-weighted state mean (not arithmetic mean of change events).

    Stop at missing markers; time intervals are measured in UTC, including DST.
    """
    points=points_for_window(samples,start,now)
    totals={}
    for i,(t,v,u) in enumerate(points):
        if v is None:
            continue
        a=_date(t,now.tzinfo)
        b=_date(points[i+1][0],now.tzinfo) if i+1<len(points) else (now if extend else a)
        while a.astimezone(timezone.utc)<b.astimezone(timezone.utc):
            boundary=(a+timedelta(days=1)).replace(hour=0,minute=0,second=0,microsecond=0)
            edge=min(b,boundary,key=lambda x:x.astimezone(timezone.utc))
            seconds=(edge.astimezone(timezone.utc)-a.astimezone(timezone.utc)).total_seconds()
            if seconds<=0:break
            key=a.date().isoformat()
            total,duration,unit=totals.get(key,(0,0,u))
            if unit==u:
                totals[key]=(total+v*seconds,duration+seconds,u)
            a=edge
    out=[]
    for i in range((now.date()-start.date()).days+1):
        key=(start.date()+timedelta(days=i)).isoformat()
        total,duration,unit=totals.get(key,(0,0,''))
        out.append([key,total/duration if duration else None,unit])
    return out


def chart_series(card,history,nights,now,extend=True):
    result=[]
    for s in card.get('series',card.get('entities',[])):
        if isinstance(s,str):s={'entity':s}
        key=s['entity'];name=s.get('name',key)
        hours=int(str(card['graph_span']).rstrip('d'))*24 if 'graph_span' in card else card.get('hours_to_show',720)
        days=max(1,(hours+23)//24)
        if key=='sensor.fitness_schlafarchiv':
            points=archive_series(name,[n for n in nights if n[0]>=(now.date()-timedelta(days=days-1)).isoformat()])
            style='line'
        else:
            samples=history.get(key,[])
            if card.get('type')=='statistics-graph':
                start=(now-timedelta(days=days-1)).replace(hour=0,minute=0,second=0,microsecond=0)
                points=daily_mean(samples,start,now,extend);style='line'
            elif daily(key) and days>=7:
                start=(now-timedelta(days=days-1)).replace(hour=0,minute=0,second=0,microsecond=0)
                points=daily_last(samples,start,now);style='line'
            else:
                start=(now.astimezone(timezone.utc)-timedelta(hours=hours)).astimezone(now.tzinfo)
                measured=key in BODY_METRICS
                points=points_for_window(samples,start,now,not measured)
                if extend and not measured and points and points[-1][1] is not None and _date(points[-1][0],now.tzinfo).timestamp()<now.timestamp():
                    points.append([_iso(now),*points[-1][1:]])
                style='measurements' if measured else 'step'
        result.append({'name':name,'points':points,'color':s.get('color'),'type':s.get('type','line'),'style':style})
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
    cutoff=(now-timedelta(days=31)).astimezone(timezone.utc)
    history=db.history(runtime.engine,metrics-{'sensor.fitness_schlafarchiv'},cutoff.replace(tzinfo=None))
    if metrics & BODY_METRICS.keys():
        first=db.first_body(runtime.engine)
        if first:
            rows=db.body_history(runtime.engine,cutoff)
            for metric in metrics & BODY_METRICS.keys():
                field,unit=BODY_METRICS[metric]
                points=[p for p in history.get(metric,[]) if _date(p[0],now.tzinfo).timestamp()<_date(first,now.tzinfo).timestamp()]
                points.extend([r['Date'],r.get(field),unit] for r in rows)
                history[metric]=sorted(points,key=lambda p:_date(p[0],now.tzinfo).timestamp())
    # If the most recent refresh failed, don't extend state lines into the outage.
    chart_now=min(now,_date(runtime.last_success,now.tzinfo),key=lambda d:d.timestamp()) if runtime.last_success else now
    nights=values.get('sensor.fitness_schlafarchiv',State()).attributes.get('rows',[])
    ctx=runtime.model.context(values,now,runtime.activity_ids)
    for section in view['sections']:
        for c in section['cards']:
            typ=c['type']
            if typ=='markdown':
                try:c['text']=runtime.model.render(c.pop('content'),ctx,raw=True)
                except Exception:c['text']='Daten noch nicht verfügbar.'
            elif typ=='sensor':c['chart']=chart_series({'entities':[{'entity':c['entity'],'name':c.get('name',c['entity'])}],'hours_to_show':c.get('hours_to_show',720)},history,nights,chart_now,bool(runtime.last_success))
            elif typ in ('history-graph','statistics-graph','custom:apexcharts-card'):c['chart']=chart_series(c,history,nights,chart_now,bool(runtime.last_success))
    return view
