import {methodologyNotes} from './methodology.mjs';
import {element, dateText, valueText, renderCharts, renderPlot} from './charts.mjs';

const dimensions = [['db','DB','All distributors'],['city','City','All cities'],
  ['transporter','Transporter','All transporters'],['vehicle','Vehicle Number','All vehicles'],
  ['status','Delivery Status','All statuses'],['timeliness','Delivery Timeliness','All timeliness']];
const limitKeys = {distributor_analysis:'distributor_top',city_analysis:'city_top',transporter_performance:'transporter_top'};
const metricOrder = ['total_mt','delivered_mt','pending_mt','in_transit_mt','outstanding_mt_percentage',
  'on_time_delivery_records','delayed_delivery_records','on_time_delivery_rate','average_standard_tat',
  'average_actual_tat','total_unique_vehicles','total_distributors'];
function statusClass(value) {return ({Delivered:'delivered',Pending:'pending','In Transit':'in-transit','On Time':'on-time',Delayed:'delayed'})[value] ?? 'unclassified';}
function filterKey(filters) {
  return JSON.stringify(['billing_start','billing_end',...dimensions.map(item=>item[0])].map(key=>{
    const value=filters[key];
    return Array.isArray(value) ? [...value].sort((a,b)=>String(a).localeCompare(String(b))) : value ?? null;
  }));
}

export class Dashboard {
  constructor(actions) {
    this.actions=actions;this.analysis=null;this.page=0;this.busy=false;this.pending={};this.submitted=null;
    document.getElementById('apply-filters').addEventListener('click',()=>this.apply());
    document.getElementById('reset-filters').addEventListener('click',()=>{
      document.getElementById('table-search').value=''; this.page=0;
      this.pending={};this.submitted={};this.renderFilters();actions.reset();
    });
    document.getElementById('retry').addEventListener('click',()=>actions.retry());
    document.getElementById('table-search').addEventListener('input',()=>{this.page=0;this.renderTable();});
    document.getElementById('page-size').addEventListener('change',()=>{this.page=0;this.renderTable();});
    document.getElementById('previous-page').addEventListener('click',()=>{this.page--;this.renderTable();});
    document.getElementById('next-page').addEventListener('click',()=>{this.page++;this.renderTable();});
    let frame=null;
    const redraw=()=>{if(frame!==null) cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>{frame=null;this.redrawPlots();});};
    window.addEventListener('resize',redraw);
    const fitMenus=()=>document.querySelectorAll('.filter-dropdown[open]').forEach(details=>this.fitFilterMenu(details));
    window.addEventListener('resize',fitMenus);
    window.addEventListener('scroll',fitMenus,{passive:true});
    window.visualViewport?.addEventListener('resize',fitMenus);
    window.visualViewport?.addEventListener('scroll',fitMenus);
    document.addEventListener('fullscreenchange',()=>{
      const tip=document.getElementById('chart-tooltip');tip.hidden=true;document.body.append(tip);
      document.querySelectorAll('.expand-button').forEach(button=>{
        const card=button.closest('.chart-card'),expanded=document.fullscreenElement===card;
        button.title=expanded?'Exit fullscreen':'View fullscreen';button.setAttribute('aria-label',`${expanded?'Exit':'View'} ${card.querySelector('h3').textContent} fullscreen`);
      });redraw();
    });
    document.addEventListener('keydown',event=>{
      if(event.key==='Escape') {
        this.closeDropdowns(true);
        document.querySelectorAll('.chart-expanded').forEach(card=>card.classList.remove('chart-expanded'));
        document.body.classList.remove('has-expanded-chart');redraw();
      }
    });
    document.addEventListener('click',event=>{
      if(!event.target.closest('.filter-dropdown')) this.closeDropdowns();
    });
  }
  closeDropdowns(restoreFocus=false, except=null) {
    document.querySelectorAll('.filter-dropdown[open]').forEach(details=>{
      if(details===except) return;
      details.open=false;
      if(restoreFocus) details.querySelector('summary').focus();
    });
  }
  fitFilterMenu(details) {
    const menu=details.querySelector('.filter-menu');
    if(!menu||!details.open)return;
    menu.style.removeProperty('--filter-menu-height');
    menu.classList.remove('viewport-constrained','opens-above');
    const viewport=window.visualViewport;
    const top=Math.max(viewport?.offsetTop??0,document.querySelector('.page-header').getBoundingClientRect().bottom)+8;
    const bottom=(viewport?.offsetTop??0)+(viewport?.height??window.innerHeight)-8;
    const bounds=menu.getBoundingClientRect(),anchor=details.getBoundingClientRect();
    const below=Math.max(0,bottom-bounds.top),above=Math.max(0,anchor.top-6-top);
    const upward=below<Math.min(bounds.height,140)&&above>below;
    if(upward)menu.classList.add('opens-above');
    const available=upward?above:below;
    if(bounds.height>available){
      menu.classList.add('viewport-constrained');
      menu.style.setProperty('--filter-menu-height',`${available}px`);
    }
  }
  updatePending() {
    this.pending=this.readFilters(false);
    const dirty=filterKey(this.pending)!==filterKey(this.analysis.active_filters);
    document.getElementById('pending-filters').hidden=!dirty;
  }
  chartOptions() {
    return Object.fromEntries(Object.entries(limitKeys).map(([key,param])=>[param,this.analysis.charts[key].limit]));
  }
  setBusy(busy) {
    this.busy=busy;
    document.getElementById('dashboard').setAttribute('aria-busy',String(busy));
    for(const selector of ['#apply-filters','#reset-filters','#upload','#choose-file','#encoding','#file','#retry','.chart-actions select','#filters input','#filters button'])
      document.querySelectorAll(selector).forEach(node=>{node.disabled=busy;});
    if(!busy) document.getElementById('upload').disabled=document.getElementById('file').files.length!==1;
    if(this.analysis&&!this.analysis.billing_date_bounds.start)
      for(const id of ['billing_start','billing_end']) document.getElementById(id).disabled=true;
  }
  setError(message) {
    const box=document.getElementById('error-banner');box.hidden=!message;
    document.getElementById('error-message').textContent=message??'';
  }
  render(analysis) {
    const old=this.analysis;
    if(!old || old.source_metadata.sha256!==analysis.source_metadata.sha256 ||
        (this.submitted!==null && filterKey(this.submitted)===filterKey(analysis.active_filters))) {
      this.pending=structuredClone(analysis.active_filters);this.submitted=null;
    }
    this.analysis=analysis;this.page=0;
    if(old?.source_metadata.sha256!==analysis.source_metadata.sha256) document.getElementById('table-search').value='';
    const badge=document.getElementById('source-badge');badge.dataset.mode=analysis.mode;
    badge.textContent=analysis.mode==='uploaded'?'Uploaded Data':'Sample Data';
    document.getElementById('selected-records').textContent=valueText(analysis.coverage.selected_records);
    const period=analysis.reporting_period;
    document.getElementById('reporting-period').textContent=period.start ? `${dateText(period.start)} to ${dateText(period.end)}` : 'Billing dates unavailable';
    document.getElementById('empty-banner').hidden=analysis.coverage.selected_records!==0;
    this.renderFilters();this.renderMetrics();this.renderQuality();
    this.updatePending();
    document.getElementById('chart-tooltip').hidden=true;
    renderCharts(document.getElementById('chart-grid'),analysis,(key,value)=>{
      const options=this.chartOptions();options[limitKeys[key]]=value;this.actions.top(options);
    });
    this.renderTable();
  }
  renderFilters() {
    const container=document.getElementById('filters');container.replaceChildren();
    const active=this.pending;
    const group=element('div',null,'filter-group billing-filter');group.dataset.filter='billing_date';
    group.append(element('span','Billing Date','filter-label'));
    const range=element('div',null,'date-range');
    for(const [key,label] of [['billing_start','Billing date start'],['billing_end','Billing date end']]) {
      const input=element('input');input.type='date';input.id=key;input.setAttribute('aria-label',label);input.value=active[key]??'';
      const bounds=this.analysis.billing_date_bounds;
      input.min=bounds.start??'';input.max=bounds.end??'';input.disabled=!bounds.start;
      input.addEventListener('input',()=>{this.updatePending();this.updateDateLimits();});
      if(key==='billing_end') range.append(element('span','to'));range.append(input);
    }
    group.append(range);
    const bounds=this.analysis.billing_date_bounds;
    group.append(element('small',bounds.start?`Available: ${dateText(bounds.start)} to ${dateText(bounds.end)}`:'No valid Billing Dates available.','date-bounds-hint'));
    container.append(group);
    this.updateDateLimits();
    for(const [key,label,placeholder] of dimensions) {
      const metadata=this.analysis.filter_options[key];
      const wrapper=element('div',null,`filter-group${metadata.available?'':' dimension-unavailable'}`);wrapper.dataset.filter=key;
      wrapper.append(element('span',label,'filter-label'));
      const details=element('details',null,'filter-dropdown'),summary=element('summary');summary.setAttribute('aria-label',label);
      summary.addEventListener('click',event=>{
        event.preventDefault();
        if(this.busy||!metadata.available) return;
        const opening=!details.open;this.closeDropdowns(false,details);details.open=opening;
        if(opening) {
          const top=details.getBoundingClientRect().top;
          const headerBottom=document.querySelector('.page-header').getBoundingClientRect().bottom;
          if(top<headerBottom+12) window.scrollBy({top:top-headerBottom-12,behavior:'instant'});
          this.fitFilterMenu(details);
        }
      });
      const caption=element('span');summary.append(caption);details.append(summary);
      const menu=element('div',null,'filter-menu');
      const search=element('input');search.type='search';search.placeholder=`Search ${label.toLowerCase()}`;search.className='option-search';search.setAttribute('aria-label',`Search ${label} options`);
      const list=element('div',null,'option-list');
      for(const option of metadata.options) {
        const row=element('label',null,'option-row');
        const input=element('input');input.type='checkbox';input.value=JSON.stringify(option.value);
        input.checked=(active[key]??[]).some(value=>value===option.value);
        row.append(input,element('span',option.label));row.dataset.search=option.label.toLocaleLowerCase();list.append(row);
        input.addEventListener('change',()=>{updateCaption();this.updatePending();});
      }
      const updateCaption=()=>{const count=list.querySelectorAll('input:checked').length;caption.textContent=!metadata.available?'Unavailable':count?`${count} selected`:placeholder;};
      updateCaption();
      search.addEventListener('input',()=>list.querySelectorAll('.option-row').forEach(row=>{row.hidden=!row.dataset.search.includes(search.value.toLocaleLowerCase());}));
      const clear=element('button','Clear selection','button quiet');clear.type='button';
      clear.addEventListener('click',()=>{list.querySelectorAll('input').forEach(input=>input.checked=false);updateCaption();this.updatePending();});
      const done=element('button','Done','button secondary');done.type='button';
      done.addEventListener('click',()=>{details.open=false;summary.focus();});
      const buttons=element('div',null,'dropdown-buttons');buttons.append(clear,done);
      menu.append(search,list,buttons);details.append(menu);wrapper.append(details);container.append(wrapper);
      if(!metadata.available) {summary.setAttribute('aria-disabled','true');summary.addEventListener('click',event=>event.preventDefault());}
    }
    const applied=Object.entries(this.analysis.active_filters).filter(([,value])=>value!==null).map(([key,value])=>{
      if(key==='billing_start'||key==='billing_end') return `${key==='billing_start'?'From':'To'} ${dateText(value)}`;
      const label=dimensions.find(item=>item[0]===key)?.[1]??key;return `${label}: ${value.length} selected`;
    });
    document.getElementById('filter-summary').textContent=applied.length?`Applied · ${applied.join(' · ')}`:'All records · All filter dimensions';
  }
  readFilters(validate=true) {
    const filters={};
    for(const key of ['billing_start','billing_end']) {
      const input=document.getElementById(key),value=input.value;
      if(validate&&!input.checkValidity()) throw new Error('Choose a valid Billing Date within the complete dataset range.');
      if(value) filters[key]=value;
    }
    if(validate&&filters.billing_start&&filters.billing_end&&filters.billing_start>filters.billing_end) throw new Error('Billing start date must be on or before the end date.');
    for(const [key] of dimensions) {
      const values=[...document.querySelectorAll(`[data-filter="${key}"] .option-list input:checked`)].map(input=>JSON.parse(input.value));
      if(values.length) filters[key]=values;
    }
    return filters;
  }
  updateDateLimits() {
    const start=document.getElementById('billing_start'),end=document.getElementById('billing_end');
    const bounds=this.analysis.billing_date_bounds;
    start.min=bounds.start??'';start.max=end.value||bounds.end||'';
    end.min=start.value||bounds.start||'';end.max=bounds.end??'';
  }
  apply() {
    if(this.busy) return;
    try {this.submitted=this.readFilters();this.closeDropdowns();this.actions.apply(this.submitted,this.chartOptions());}
    catch(error) {this.setError(error.message);}
  }
  renderMetrics() {
    const container=document.getElementById('kpi-cards');container.replaceChildren();
    for(const key of metricOrder) {
      const metric=this.analysis.kpis[key];
      const card=element('article',null,'kpi-card');card.dataset.kpi=key;
      const label=element('h2',metric.label,'kpi-label');
      if(metric.provisional) label.append(element('span','Provisional','provisional-mark'));
      const amount=element('div',null,'kpi-number');amount.append(element('span',valueText(metric.value),'kpi-value'),element('span',metric.unit,'kpi-unit'));
      let note=key.includes('average')?'Matched completed-record cohort':key.includes('records')||key==='on_time_delivery_rate'?'Valid completed timeliness':key==='total_distributors'?'Normalized distributor names':key==='total_unique_vehicles'?'Distinct normalized vehicles':'Valid positive quantities';
      if(metric.value===null) note=metric.unavailable_reason?.replaceAll('_',' ')??'No eligible data';
      if(key==='outstanding_mt_percentage') {
        const within=this.analysis.coverage.quantity.outstanding_within_limit;
        if(within===false) {card.classList.add('alert');note='Above the approved 10% limit';}
        else if(within===true) note='Within the approved 10% limit';
      }
      card.append(label,amount,element('p',note,'kpi-note'));container.append(card);
    }
  }
  renderQuality() {
    const coverage=this.analysis.coverage;
    document.getElementById('quality-summary').textContent=`${this.analysis.provisional?'Provisional results':'Data coverage'} · ${coverage.invalid_quantity_records} quantity records excluded · ${coverage.unclassified_delivered_timeliness_records} completed records without valid timeliness`;
    const details=document.getElementById('quality-details');details.replaceChildren();
    const notes=[...this.analysis.warnings,...methodologyNotes(this.analysis).map(text=>`Data & Methodology Notes: ${text}`),
      `Unclassified operational quantity: ${valueText(coverage.quantity.unclassified_mt)} MT.`,
      `Unidentified distributor names: ${coverage.unidentified_distributor_records} records.`,
      'Missing and excluded values remain available in the selected records. Quantity exclusions do not remove record-based delivery measures.'];
    for(const note of notes) details.append(element('li',note));
    for(const error of this.analysis.validation_exceptions.slice(0,10)) {
      const row=error.original_row_number??error.source_record_position;
      details.append(element('li',`Source row ${row??'unavailable'} · ${error.original_column_name??'Record'}: ${error.explanation} ${error.recommended_action}`));
    }
    if(this.analysis.validation_exceptions.length>10) details.append(element('li','Additional source exceptions are retained in the analysis result.'));
  }
  cellText(row,column) {
    const value=row[column.key];
    if(column.format==='date') return dateText(value);
    if(column.key==='quantity_mt'&&value===null) return 'Excluded';
    if(column.key==='status'&&value===null) return 'Unclassified';
    if(column.key==='timeliness'&&value===null) return ['Pending','In Transit'].includes(row.status)?'Not applicable':'Unclassified';
    if(['distributor','city','transporter','vehicle'].includes(column.key)&&value===null) return 'Unidentified';
    return ['quantity','number'].includes(column.format) ? valueText(value) : value === null || value === undefined ? 'N/A' : String(value);
  }
  renderTable() {
    if(!this.analysis) return;
    const {columns,rows}=this.analysis.table;
    const search=document.getElementById('table-search').value.trim().toLocaleLowerCase();
    const selected=rows.filter(row=>!search||columns.some(column=>this.cellText(row,column).toLocaleLowerCase().includes(search))||String(row.ship_to_party_code??'').toLocaleLowerCase().includes(search));
    const size=Number(document.getElementById('page-size').value);
    const pages=Math.max(1,Math.ceil(selected.length/size));this.page=Math.max(0,Math.min(this.page,pages-1));
    const head=document.getElementById('table-head');head.replaceChildren();const header=element('tr');
    columns.forEach(column=>{const th=element('th',column.label);th.scope='col';if(['quantity','number'].includes(column.format)) th.classList.add('numeric');header.append(th);});head.append(header);
    const body=document.getElementById('table-body');body.replaceChildren();
    for(const row of selected.slice(this.page*size,(this.page+1)*size)) {
      const tr=element('tr');tr.dataset.recordId=row.record_id;
      for(const column of columns) {
        const td=element('td');const text=this.cellText(row,column);td.title=text;
        if(column.format==='status') td.append(element('span',text,`status-pill status-${statusClass(row[column.key])}`));
        else td.textContent=text;
        if(['quantity','number'].includes(column.format)) td.classList.add('numeric');
        if(column.key==='quantity_mt'&&row.quantity_mt===null) {td.classList.add('excluded-quantity');td.title=`Source quantity: ${row.source_quantity ?? 'N/A'} · ${row.quantity_exclusion_reason}`;}
        if(column.key==='distributor') td.title=`${text} · Ship to Party code: ${row.ship_to_party_code ?? 'N/A'}`;
        tr.append(td);
      }
      body.append(tr);
    }
    if(!selected.length) {const tr=element('tr');const cell=element('td',rows.length?'No records match this table search.':'No records match the active dashboard filters.');cell.colSpan=columns.length;tr.append(cell);body.append(tr);}
    document.getElementById('table-summary').textContent=`${selected.length ? this.page*size+1 : 0}–${Math.min((this.page+1)*size,selected.length)} of ${selected.length} table matches · ${rows.length} filtered records`;
    document.getElementById('previous-page').disabled=this.page===0;
    document.getElementById('next-page').disabled=this.page>=pages-1;
  }
  redrawPlots() {
    if(!this.analysis) return;
    document.getElementById('chart-tooltip').hidden=true;
    document.querySelectorAll('[data-chart]').forEach(card=>renderPlot(card,card.dataset.chart,this.analysis.charts[card.dataset.chart],this.analysis));
  }
}
