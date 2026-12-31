import {el, card, chart, field, progress, format} from './ui.js?v=012';
import {css} from './style.js?v=012';
class SomaPanel extends HTMLElement {
  constructor(){
    super();this.attachShadow({mode:'open'});this.path='allgemein';
    this.busy=false;this.data=null;this.sequence=0;this.profileId='';
  }
  set hass(value){
    const changed=this._hass?.user?.id!==value?.user?.id;
    this._hass=value;
    if(changed){this.sequence++;this.busy=false;this.data=null;this.profileId='';this.cleanup=null;this.notice='';this.error='';}
    if(this.isConnected&&!this.data&&!this.busy&&!this.error){this.render();this.load();}
  }
  set narrow(value){this._narrow=value;this.toggleAttribute('narrow',!!value);}
  connectedCallback(){
    this.render();if(this._hass)this.load();
    this.timer=setInterval(()=>{if(!this.busy&&!this.shadowRoot.activeElement?.matches('input,select,textarea'))this.load(false);},60000);
  }
  disconnectedCallback(){clearInterval(this.timer);this.sequence++;this.busy=false;this.data=null;this.cleanup=null;}
  async load(){
    if(!this._hass||this.busy)return;
    const id=++this.sequence;this.busy=true;
    try{
      const result=await this._hass.callWS({type:'dodena_soma/read',view:this.path,profile_id:this.profileId});
      if(id!==this.sequence)return;
      if(this.profileId&&result.profile_id!==this.profileId)throw new Error('Profilantwort stimmt nicht überein.');
      this.profileId=result.profile_id;this.data=result;this.error='';
    }catch(e){
      if(id===this.sequence){this.data=null;this.cleanup=null;this.error=e.message||'SOMA nicht verfügbar';}
    }finally{
      if(id===this.sequence){this.busy=false;if(this.isConnected)this.render();}
    }
  }
  switchProfile(id){
    if(this.busy||!id||id===this.profileId)return;
    this.sequence++;this.profileId=id;this.data=null;this.cleanup=null;this.notice='';this.error='';
    this.render();this.load();
  }
  async action(action,key='',value=null,confirmText=''){
    if(this.busy||!this.profileId||!this.data)return;
    if(confirmText&&!window.confirm(confirmText))return;
    this.busy=true;const id=++this.sequence, profile=this.profileId;
    try{
      const result=await this._hass.callWS({type:'dodena_soma/write',profile_id:profile,action,key,value});
      if(id!==this.sequence)return;
      if(action==='profile_create'){
        this.profileId=result.profile_id;this.data=null;this.cleanup=null;this.notice='Profil erstellt.';
      }
      if(action==='profile_bind')this.notice='Profilzuordnung gespeichert.';
      if(action==='cleanup_preview')this.cleanup=result;
      if(action==='cleanup_apply'){this.cleanup=null;this.notice=result.count+' redundante Messpunkte bereinigt.';}
      if(action==='upload'||action==='sync_resolve')this.notice='Upload: '+this.statusLabel(result.status);
      if(action==='export'){
        const url=URL.createObjectURL(new Blob([JSON.stringify(result,null,2)],{type:'application/json'}));
        const a=el('a',{href:url,download:`soma-${profile}-${key}.json`});a.click();
        setTimeout(()=>URL.revokeObjectURL(url),1000);
      }
      this.error='';
    }catch(e){
      if(id!==this.sequence)return;
      this.error=e.message||'Aktion fehlgeschlagen';
      if(e.code==='unauthorized'){this.data=null;this.cleanup=null;}
      this.busy=false;this.render();return;
    }
    if(id===this.sequence){this.busy=false;await this.load();}
  }
  statusLabel(status){return ({pending:'Wartet',failed:'Vor Versand fehlgeschlagen',sending:'Versand unklar',attempted:'Versand unklar (v0.1.0)',review:'Prüfung erforderlich',submitted:'HA-Aktion abgeschlossen',confirmed:'Im Zielsystem bestätigt',cancelled:'Abgebrochen'})[status]||status||'Unbekannt';}
  syncPanel(){
    const sync=this.data.sync||{}, jobs=sync.jobs||[],counts=sync.counts||{};
    return card(el('h2',{},'Synchronisierung'),
      this.data.admin?this.settingsField('input_boolean.fitness_soma_auto_garmin'):null,
      this.data.admin?this.settingsField('input_boolean.fitness_soma_auto_yazio'):null,
      el('small',{},'Automatik nur für neue Messungen. Ausstehende Aufträge werden bei ausgeschalteter Automatik pausiert.'),
      ...['garmin','yazio'].map(t=>el('div',{class:'line'},t.toUpperCase(),sync.last?.[t]?(sync.last[t].updated?'Letzte HA-Übergabe/Bestätigung: '+new Date(sync.last[t].updated).toLocaleString('de-DE'):'Letzte übergebene Messung: '+sync.last[t].measurement):'Noch keine Übergabe')),
      el('small',{},Object.entries(counts).map(([k,v])=>this.statusLabel(k)+': '+v).join(' · ')||'Warteschlange leer'),
      ...jobs.map(job=>{
        const unresolved=['pending','failed','review','sending','attempted'].includes(job.status);
        const uncertain=['review','sending','attempted'].includes(job.status);
        return el('div',{class:'line'},el('span',{},job.key+' · '+this.statusLabel(job.status)),
          job.reason?el('small',{},({service_unavailable:'Zielaktion nicht verfügbar',destination_unavailable:'Zielkonto nicht verfügbar',destination_changed:'Zielkonto geändert',delivery_uncertain:'Übertragung nicht eindeutig',measurement_missing:'Messung fehlt',verified_by_user:'Manuell bestätigt',cancelled_by_user:'Manuell abgebrochen'})[job.reason]||job.reason):null,
          unresolved?el('button',{onclick:()=>this.action('sync_resolve',job.key,'retry','Zielsystem geprüft und Messung dort nicht vorhanden? Erneut senden?')},'Erneut senden'):null,
          uncertain?el('button',{onclick:()=>this.action('sync_resolve',job.key,'confirm','Ist diese Messung im Zielsystem vorhanden?')},'Als bestätigt markieren'):null,
          unresolved?el('button',{onclick:()=>this.action('sync_resolve',job.key,'cancel','Auftrag abbrechen? Die lokale Messung bleibt erhalten.')},'Abbrechen'):null);
      }));
  }
  cleanupPanel(){return card(el('h2',{},'Datenbankbereinigung'),el('p',{},'Nur redundante Polling-Punkte aus v0.1.0. Originalmessungen und Tagesarchive bleiben erhalten. Vorher MariaDB sichern.'),
      el('button',{onclick:()=>this.action('cleanup_preview')},'Vorschau berechnen'),
      this.cleanup?el('div',{class:'line'},this.cleanup.count+' löschbare Punkte (max. '+this.cleanup.limit+' je Durchlauf)',
        this.cleanup.count?el('button',{onclick:()=>this.action('cleanup_apply','',this.cleanup.token,'MariaDB gesichert? '+this.cleanup.count+' redundante Punkte entfernen?')},'Bereinigen'):null):null);}
  goto(path){if(this.busy)return;this.path=path;this.data=null;this.render();this.load();}
  state(key){return this.data?.states?.[key]||{state:'unknown',unit:''};}
  settingsField(key){const spec=this.data.specs[key];return spec?field(spec,this.data.settings[key],v=>this.action('setting',key,v)):el('span',{},'–');}
  visible(c){return (c.visibility||[]).every(v=>{const s=this.state(v.entity).state;if(v.condition==='state'){const a=Array.isArray(v.state_not)?v.state_not:[v.state_not];return v.state!==undefined?s===v.state:!a.includes(s);}if(v.condition==='numeric_state'){const n=Number(s);return s!=='unknown'&&s!=='unavailable'&&Number.isFinite(n)&&(v.above===undefined||n>v.above)&&(v.below===undefined||n<v.below);}return true;});}
  renderCard(c){if(!this.visible(c))return null;const t=c.type;const s=this.state(c.entity);const name=c.name||c.title||c.entity||'';
    if(t==='heading')return el('h2',{},el('ha-icon',{icon:c.icon||'mdi:chart-line'}),c.heading||'');
    if(t==='tile'||t==='gauge'||t==='sensor'){
      if(this.data.specs[c.entity])return card(this.settingsField(c.entity));
      if(c.entity==='script.waage_sync'&&!this.data.admin)return null;
      if(c.entity?.startsWith('script.'))return card(el('button',{onclick:()=>this.action('script',c.entity,null,'Aktion ausführen?')},name));
      const color={orange:'#fb8c00',blue:'#42a5f5',teal:'#26a69a',cyan:'#29b6f6',red:'#e53935',indigo:'#7986cb',purple:'#ab47bc',pink:'#ec407a',green:'#43a047',amber:'#ffb300'}[c.color]||'var(--soma-accent)';
      const value=el('div',{class:'metric'},el('ha-icon',{icon:c.icon||'mdi:chart-line',style:`color:${color}`}),el('span',{},format(s.state,s.unit)));let nodes=[el('div',{class:'label'},name),value];
      if(t==='gauge'){
        const n=Number(s.state),valid=Number.isFinite(n)&&!['','unknown','unavailable'].includes(s.state),min=c.min??0,max=c.max??100,p=valid?Math.max(0,Math.min(100,(n-min)/(max-min)*100)):0;
        let col=color;for(const seg of c.segments||[])if(valid&&n>=seg.from)col=seg.color;if(c.severity&&valid)col=n>=c.severity.green?'#43a047':n>=c.severity.yellow?'#fbc02d':'#db4437';nodes.push(el('div',{class:'track'},el('div',{class:'fill',style:`width:${p}%;background:${col}`})),el('small',{},`${min} – ${max}`));
      }
      if(c.chart)nodes.push(chart(c.chart,c));return card(...nodes);
    }
    if(t==='markdown')return card(el('pre',{class:'note'},c.text||'–'));
    if(t==='progress'){const colors=['#26a69a','#42a5f5','#e5a13c'];const pairs=c.entity_id||[];return card(...Array.from({length:pairs.length/2},(_,i)=>{const a=pairs[i*2],b=pairs[i*2+1],label=a.includes('kalorien')?'Energieaufnahme':a.includes('wasser')?'Wasser':a.includes('eiweiss')?'Eiweiß':a.includes('kohlenhydrate')?'Kohlenhydrate':'Fett';return progress(label,this.state(a),this.state(b),a.includes('kalorien')?'#fb8c00':a.includes('wasser')?'#29b6f6':colors[i]);}));}
    if(t==='entities')return card(el('h3',{},c.title||''),...c.entities.map(e=>{const key=typeof e==='string'?e:e.entity;return this.data.specs[key]?this.settingsField(key):el('div',{class:'line'},el('span',{},e.name||key),el('strong',{},format(this.state(key).state,this.state(key).unit)));}));
    if(t==='button'&&c.entity==='script.waage_sync'&&!this.data.admin)return null;
    if(t==='button')return card(el('button',{onclick:()=>this.action('script',c.entity,null,c.tap_action?.confirmation?.text||'Aktion ausführen?')},name));
    if(t==='calendar')return card(el('h3',{},c.title||'Trainingsplan'),...(this.data.calendar||[]).map(e=>el('div',{class:'line'},e.start,e.summary)),(!this.data.calendar?.length?el('small',{},'Keine geplanten Trainings verfügbar.'):null));
    if(c.chart)return card(el('h3',{},c.title||''),chart(c.chart,c));return null;
  }
  profilePanel(){
    const d=this.data,current=d.profiles.find(p=>p.id===this.profileId);
    const userSelect=(value='')=>{
      const choices=[el('option',{value:''},'Nicht zugeordnet'),...d.users.map(u=>el('option',{value:u.id},u.name))];
      if(value&&!d.users.some(u=>u.id===value))choices.push(el('option',{value},'Nicht verfügbarer Benutzer'));
      const select=el('select',{},...choices);select.value=value;return select;
    };
    const name=el('input',{value:current.name,maxlength:'80','aria-label':'Profilname'});
    const owner=userSelect(current.user_id||'');
    const newName=el('input',{value:'',maxlength:'80',placeholder:'Name','aria-label':'Neuer Profilname'});
    const newOwner=userSelect();
    return card(el('h2',{},'Benutzerprofile'),
      el('small',{},'Jedes Profil hat eigene Messwerte, Einstellungen, Datenquellen und Aufträge. HA-Administratoren können alle Profile verwalten.'),
      el('div',{class:'line'},el('label',{},'Aktuelles Profil'),name,owner,
        el('button',{onclick:()=>this.action('profile_bind',current.id,{name:name.value,user_id:owner.value},
          owner.value!==(current.user_id||'')?'Benutzerzuordnung ändern? Der neue Benutzer erhält Zugriff auf die gesamte Historie dieses Profils. Bei Entzug eines bestehenden Benutzers ändert sich die Webhook-URL.':'')},'Zuordnung speichern')),
      el('div',{class:'line'},el('label',{},'Neues Profil'),newName,newOwner,
        el('button',{onclick:()=>this.action('profile_create','',{name:newName.value,user_id:newOwner.value})},'Profil anlegen')),
      el('small',{},'Profil-ID (für Automationen): '+current.id));
  }
  sourcePanel(){
    const d=this.data,sourceList=el('div',{class:'sources'});
    const list=el('datalist',{id:'entities'},...Object.keys(this._hass.states||{})
      .filter(k=>/^(sensor|input_number|calendar|script)\./.test(k)).map(k=>el('option',{value:k})));
    for(const key of d.sources){
      const input=el('input',{value:d.mapping[key]||'',placeholder:'Nicht zugeordnet',list:'entities',maxlength:'128'});
      sourceList.append(el('div',{class:'line'},el('label',{},key),input,
        el('button',{onclick:()=>this.action('source',key,input.value)},'Speichern')));
    }
    const activity=el('select',{},el('option',{value:''},'Kein Konto'),...d.garmin_entries.map(e=>el('option',{value:e.id},e.title)));
    activity.value=d.activity_entry;
    return card(el('h2',{},'Datenquellen'),
      el('small',{},'Leere Zuordnungen bleiben unbenutzt. Jede Datenquelle und jedes Anbieterkonto kann nur einem Profil zugeordnet werden.'),
      el('label',{},'Garmin-Aktivitätskonto'),activity,
      el('button',{onclick:()=>this.action('activity_entry','',activity.value)},'Konto speichern'),
      list,sourceList);
  }
  bodyPanel(){
    const d=this.data;
    const input=el('textarea',{placeholder:'{"Date":"2026-01-01T08:00:00+01:00","Weight":75.0}',rows:'5'});
    const nodes=[el('h2',{},'Tanita')];
    if(d.admin){
      nodes.push(el('p',{},'Lokaler POST-Webhook dieses Profils. Die URL wie ein Passwort behandeln.'),el('code',{},`/api/webhook/${d.webhook}`));
    }
    nodes.push(input,el('button',{onclick:()=>{
      try{this.action('tanita','',JSON.parse(input.value));}catch{this.error='Ungültiges JSON';this.render();}
    }},'Messung lokal speichern'));
    if(d.admin){
      const garmin=el('select',{},el('option',{value:''},'Bitte auswählen'),
        ...Object.entries(this._hass.states||{}).filter(([k,s])=>k.startsWith('sensor.')&&s.attributes?.device_class==='weight')
          .map(([k,s])=>el('option',{value:k},s.attributes.friendly_name||k)));
      garmin.value=d.settings['input_text.fitness_soma_garmin_weight'];
      const yazio=el('select',{},el('option',{value:''},'Bitte auswählen'),...d.yazio_entries.map(e=>el('option',{value:e.id},e.title)));
      yazio.value=d.settings['input_text.fitness_soma_yazio_entry'];
      nodes.push(el('label',{},'Garmin-Ziel'),garmin,
        el('button',{onclick:()=>this.action('setting','input_text.fitness_soma_garmin_weight',garmin.value)},'Garmin-Ziel speichern'),
        el('small',{},d.garmin_multi_upload?'Garmin-Mehrkontenversand: kompatible Anbieter-Version erkannt. Zielkonto vor dem Einsatz prüfen.':'Garmin-Mehrkontenversand benötigt eine unterstützte Anbieter-Version ab 3.0.3.'),
        el('label',{},'YAZIO-Ziel'),yazio,
        el('button',{onclick:()=>this.action('setting','input_text.fitness_soma_yazio_entry',yazio.value)},'YAZIO-Ziel speichern'),el('small',{},'YAZIO-Mehrkontenversand ist bis zur Prüfung der Anbieterschnittstelle gesperrt.'));
    }
    nodes.push(el('button',{onclick:()=>this.action('upload','garmin',null,'Letzte lokale Messung an das zugeordnete Garmin-Konto übertragen?')},'An Garmin senden'),
      el('button',{onclick:()=>this.action('upload','yazio',null,'Gewicht an das zugeordnete YAZIO-Konto übertragen?')},'An YAZIO senden'));
    return card(...nodes);
  }
  settings(){
    const d=this.data;
    return el('div',{class:'settings'},
      d.admin?this.profilePanel():null,
      card(el('h2',{},'Profil und Modelle'),...Object.keys(d.specs)
        .filter(k=>!k.includes('soma_garmin_weight')&&!k.includes('soma_yazio_entry')&&!k.includes('soma_auto_'))
        .map(k=>this.settingsField(k))),
      d.admin?this.sourcePanel():null,this.bodyPanel(),this.syncPanel(),
      d.admin&&this.profileId==='legacy'?this.cleanupPanel():null,
      card(el('h2',{},'Export'),
        d.admin&&this.profileId==='legacy'?el('button',{onclick:()=>this.action('import','',null,'Vorhandene Fitness-V5.6-Daten in das Bestandsprofil übernehmen?')},'Fitness V5.6 übernehmen'):null,
        ...['night','day','body','model','extrema'].map(k=>el('button',{onclick:()=>this.action('export',k)},`${k} exportieren (max. 1000)`))));
  }
  profileSelector(){
    const profiles=this.data?.profiles||[];
    if(!profiles.length)return null;
    if(profiles.length===1)return el('strong',{class:'profile-name'},profiles[0].name);
    const select=el('select',{'aria-label':'SOMA Profil',onchange:()=>this.switchProfile(select.value)},...profiles.map(p=>el('option',{value:p.id},p.name)));
    select.value=this.profileId;select.disabled=this.busy;return select;
  }
  render(){const root=this.shadowRoot;root.replaceChildren(el('style',{},css));const header=el('header',{},el('button',{class:'hamburger','aria-label':'Home Assistant Menü',onclick:()=>this.dispatchEvent(new CustomEvent('hass-toggle-menu',{bubbles:true,composed:true}))},el('ha-icon',{icon:'mdi:menu'})),el('ha-icon',{class:'logo',icon:'mdi:heart-pulse'}),el('div',{},el('div',{class:'wordmark'},'SOMA'),el('small',{},'by DODENA · v0.1.2')),this.profileSelector(),el('button',{class:'refresh',onclick:()=>this.load()},el('ha-icon',{icon:'mdi:refresh'})));const nav=el('nav',{},...(this.data?.views||[{title:'Übersicht',path:'allgemein',icon:'mdi:view-dashboard-outline'},{title:'Körperanalyse',path:'koerperanalyse',icon:'mdi:scale-bathroom'},{title:'Fitness',path:'fitness',icon:'mdi:run'},{title:'Sport',path:'sport',icon:'mdi:dumbbell'},{title:'Schlaf',path:'schlaf',icon:'mdi:weather-night'},{title:'Food',path:'food',icon:'mdi:food-apple'}]).concat([{title:'Einstellungen',path:'settings',icon:'mdi:cog'}]).map(v=>el('button',{class:this.path===v.path?'active':'',onclick:()=>this.goto(v.path)},el('ha-icon',{icon:v.icon}),v.title)));
    const main=el('main',{});if(this.notice)main.append(el('div',{class:'status',role:'status'},this.notice));if(this.error)main.append(el('div',{class:'error',role:'alert'},this.error));if(!this.data){main.append(el('p',{},this.error?'Bei fehlender Profilzuordnung bitte an einen HA-Administrator wenden.':'Daten werden geladen …'));}else{main.append(el('div',{class:'status'},this.data.last_success?`Stand: ${new Date(this.data.last_success).toLocaleString('de-DE')}`:'Datenbank / Aktualisierung nicht verfügbar',({conflict:' · Datenquellenkonflikt – Zuordnung prüfen',waiting:' · Warte auf Datenquellen',partial:' · Einige Datenquellen noch nicht verfügbar',unconfigured:' · Datenquellen noch nicht zugeordnet',unavailable:' · Aktualisierung nicht verfügbar'})[this.data.source_status]||'',this.data.errors.length?` · ${this.data.errors.length} Modellfehler`:''));if(this.data.errors.length)main.append(el('details',{},el('summary',{},'Modelldiagnose'),el('pre',{},this.data.errors.join('\n'))));if(this.path==='settings')main.append(this.settings());else if(this.data.view){main.append(el('h1',{},this.data.view.title));main.append(el('div',{class:'sections'},...this.data.view.sections.map(s=>el('section',{},...s.cards.map(c=>{const node=this.renderCard(c);if(node&&(c.grid_options?.columns==='full'||c.grid_options?.columns===12))node.style.gridColumn='1/-1';return node;}).filter(Boolean)))));}}
    root.append(header,el('div',{class:'layout'},nav,main));
  }
}
if(!customElements.get('dodena-soma-panel-v012'))customElements.define('dodena-soma-panel-v012',SomaPanel);
