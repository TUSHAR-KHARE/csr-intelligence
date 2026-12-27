// SVG calculations below place marks only. Every label/value/cohort comes from Python.
const NS = 'http://www.w3.org/2000/svg';
import {formatNumber} from './format.mjs';
const colors = new Map([['Delivered','#248664'],['On Time','#248664'],['Pending','#c5994b'],
  ['In Transit','#5785b0'],['Delayed','#ce7367']]);
export const chartDefinitions = [
  ['delivery_status','Delivery Status','Valid quantities by operational status','third'],
  ['delivery_performance','Delivery Performance','Completed records with valid timeliness','third'],
  ['tat_comparison','TAT Comparison','Equal record weights · Matched completed cohort','third'],
  ['daily_billing_trend','Daily Billing Trend','Valid MT by billing date','wide'],
  ['distributor_analysis','Distributor Analysis','Valid MT by normalized distributor name',''],
  ['city_analysis','City Analysis','Valid MT by city',''],
  ['transporter_performance','Transporter Performance','Delivery record counts · Exclusive categories','wide'],
];

export function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}
function svgElement(tag, attrs = {}, text) {
  const node = document.createElementNS(NS,tag);
  for (const [key,value] of Object.entries(attrs)) node.setAttribute(key,String(value));
  if (text !== undefined) node.textContent = String(text);
  return node;
}
export function dateText(value) {
  if (!value) return 'N/A';
  const [year,month,day] = String(value).slice(0,10).split('-');
  return `${day}-${month}-${year}`;
}
export const valueText = formatNumber;
function plot(body, height) {
  const width = Math.max(280,body.clientWidth - 4);
  const svg = svgElement('svg',{viewBox:`0 0 ${width} ${height}`,role:'img'});
  body.append(svg); return {svg,width};
}
function tooltip(mark, text) {
  mark.setAttribute('tabindex','0'); mark.setAttribute('aria-label',text);
  mark.append(svgElement('title',{},text));
  const tip = document.getElementById('chart-tooltip');
  const show = event => {
    const host=document.fullscreenElement??document.body;
    if(tip.parentElement!==host) host.append(tip);
    const box = mark.getBoundingClientRect();
    tip.textContent = text; tip.hidden = false;
    const x = event.clientX ?? box.left + box.width/2;
    const y = event.clientY ?? box.top;
    tip.style.left = `${Math.max(8,Math.min(x+12,window.innerWidth-tip.offsetWidth-10))}px`;
    tip.style.top = `${Math.max(8,Math.min(y+15,window.innerHeight-tip.offsetHeight-10))}px`;
    mark.setAttribute('aria-describedby','chart-tooltip');
  };
  for (const name of ['pointerenter','pointermove','focus']) mark.addEventListener(name,show);
  for (const name of ['pointerleave','blur']) mark.addEventListener(name,()=>{tip.hidden=true;});
}
function legend(body, labels) {
  const list = element('div',null,'legend');
  const tones = {'Delivered':'green','On Time':'green','Pending':'amber','In Transit':'blue','Delayed':'red'};
  for (const [label,value] of labels) {
    const item = element('span',null,'legend-item');
    item.append(element('i',null,`legend-dot tone-${tones[label] ?? 'blue'}`),element('span',`${label}${value === undefined ? '' : ` · ${valueText(value)}`}`));
    list.append(item);
  }
  body.append(list);
}
function donut(body, chart, analysis, key) {
  const svg = svgElement('svg',{viewBox:'0 0 240 180',role:'img','aria-label':chart.label});
  body.append(svg);
  const cx=120,cy=86,radius=62,circumference=2*Math.PI*radius;
  svg.append(svgElement('circle',{cx,cy,r:radius,fill:'none',stroke:'#edf2ed','stroke-width':20}));
  const values = chart.data.map(item=>Number(item.value));
  const scale=Math.max(...values,1);
  const geometricTotal = values.reduce((total,value)=>total+value/scale,0);
  let offset=0;
  chart.data.forEach((item,index)=>{
    const length = geometricTotal ? (values[index]/scale)/geometricTotal*circumference : 0;
    if (length>0) {
      const circle = svgElement('circle',{cx,cy,r:radius,fill:'none',stroke:colors.get(item.label) ?? '#5785b0',
        'stroke-width':20,'stroke-dasharray':`${length} ${circumference-length}`,
        'stroke-dashoffset':-offset,transform:`rotate(-90 ${cx} ${cy})`});
      tooltip(circle,`${item.label}: ${valueText(item.value)} ${chart.unit}`);svg.append(circle);
    }
    offset+=length;
  });
  const total = key==='delivery_status' ? analysis.coverage.quantity.classified_mt : analysis.coverage.valid_timeliness_records;
  const center=valueText(total);
  svg.append(svgElement('text',{x:cx,y:cy+2,'text-anchor':'middle',fill:'#214a36','font-size':Math.min(21,165/center.length),'font-weight':650},center));
  svg.append(svgElement('text',{x:cx,y:cy+21,'text-anchor':'middle',fill:'#849588','font-size':10},key==='delivery_status'?'CLASSIFIED MT':'ELIGIBLE RECORDS'));
  legend(body,chart.data.map(item=>[item.label,item.value]));
}
function verticalBars(body, chart, analysis) {
  const {svg,width}=plot(body,215),base=171;
  const top = Math.max(...chart.data.map(item=>Number(item.value)),1)*1.2;
  for(let tick=0;tick<4;tick++) {
    const y=base-tick/3*135;
    svg.append(svgElement('line',{x1:25,x2:width-10,y1:y,y2:y,stroke:'#e9eeea'}));
  }
  chart.data.forEach((item,index)=>{
    const x=width*(index? .68:.32),height=Number(item.value)/top*135;
    const group=svgElement('g');
    group.append(svgElement('rect',{x:x-25,y:base-height,width:50,height,rx:4,fill:index?'#248664':'#7593ae'}));
    const key=index?'average_actual_tat':'average_standard_tat';
    group.append(svgElement('text',{x,y:base-height-10,'text-anchor':'middle',fill:'#345443','font-size':13,'font-weight':650},valueText(analysis.kpis[key].value)));
    group.append(svgElement('text',{x,y:197,'text-anchor':'middle',fill:'#748b7c','font-size':10},index?'Actual TAT':'Standard TAT'));
    tooltip(group,`${item.label}: ${valueText(item.value)} days`);svg.append(group);
  });
}
function dailyLine(body, chart) {
  const {svg,width}=plot(body,235),right=15,base=190,height=155;
  const top=Math.max(...chart.data.map(item=>Number(item.value)),1)*1.1;
  const left=Math.min(width*.3,Math.max(48,valueText(top).length*6+12));
  for(let tick=0;tick<4;tick++) {
    const y=base-tick/3*height;
    svg.append(svgElement('line',{x1:left,x2:width-right,y1:y,y2:y,stroke:'#e8eeea'}));
    svg.append(svgElement('text',{x:left-9,y:y+4,'text-anchor':'end',fill:'#7b9082','font-size':10},valueText(top*tick/3)));
  }
  const points=chart.data.map((item,index)=>[
    chart.data.length===1 ? left+(width-left-right)/2 : left+index/(chart.data.length-1)*(width-left-right),
    base-Number(item.value)/top*height]);
  svg.append(svgElement('polygon',{points:`${points[0][0]},${base} ${points.map(p=>p.join(',')).join(' ')} ${points.at(-1)[0]},${base}`,fill:'#e4f1e9'}));
  svg.append(svgElement('polyline',{points:points.map(p=>p.join(',')).join(' '),fill:'none',stroke:'#248664','stroke-width':2.5}));
  chart.data.forEach((item,index)=>{
    const [x,y]=points[index];
    const dot=svgElement('circle',{cx:x,cy:y,r:4,fill:'#fff',stroke:'#248664','stroke-width':2});
    tooltip(dot,`${dateText(item.date)}: ${valueText(item.value)} MT`);svg.append(dot);
    if(index%Math.max(1,Math.ceil(chart.data.length/(width<400?4:9)))===0 || index===chart.data.length-1)
      svg.append(svgElement('text',{x,y:215,'text-anchor':'middle',fill:'#7b9082','font-size':10},dateText(item.date).slice(0,5)));
  });
}
function horizontalBars(body, chart, stacked=false) {
  const {svg,width}=plot(body,Math.max(150,chart.data.length*34+15));
  const labelWidth=Math.min(174,width*.39);
  const longest=Math.max(...chart.data.map(item=>valueText(stacked?item.total_records:item.value).length));
  const right=Math.max(70,Math.min(width*.3,longest*6.5+12)),plotWidth=width-labelWidth-right;
  const max=Math.max(...chart.data.map(item=>Number(stacked?item.total_records:item.value)),1);
  chart.data.forEach((item,index)=>{
    const y=12+index*34;
    const maxCharacters=Math.max(10,Math.floor((labelWidth-16)/5.6));
    const labelText=item.label.length>maxCharacters?`${item.label.slice(0,maxCharacters-7)}…${item.label.slice(-6)}`:item.label;
    const label=svgElement('text',{x:labelWidth-12,y:y+12,'text-anchor':'end',fill:'#5f7969','font-size':10},labelText);
    label.append(svgElement('title',{},item.label));svg.append(label);
    svg.append(svgElement('rect',{x:labelWidth,y,width:plotWidth,height:17,rx:3,fill:'#f0f4f0'}));
    if(stacked) {
      let x=labelWidth;
      for(const category of chart.series) {
        const value=item.counts[category],length=value/max*plotWidth;
        const rect=svgElement('rect',{x,y,width:length,height:17,fill:colors.get(category)});
        if(value>0) {tooltip(rect,`${item.label}\n${category}: ${value} records`);svg.append(rect);}
        x+=length;
      }
      const text=svgElement('text',{x:labelWidth+plotWidth+7,y:y+12,fill:'#446651','font-size':10},valueText(item.total_records));
      tooltip(text,`${item.label}: ${item.total_records} total records\n${item.unclassified_records} unclassified`);svg.append(text);
    } else {
      const rect=svgElement('rect',{x:labelWidth,y,width:Number(item.value)/max*plotWidth,height:17,rx:3,fill:'#58967b'});
      tooltip(rect,`${item.label}: ${valueText(item.value)} MT`);svg.append(rect);
      svg.append(svgElement('text',{x:labelWidth+plotWidth+7,y:y+12,fill:'#446651','font-size':10},valueText(item.value)));
    }
  });
  if(stacked) legend(body,chart.series.map(label=>[label,undefined]));
}
export function chartNote(key, chart) {
  if(key==='delivery_status') return `Unclassified: ${valueText(chart.unclassified_mt)} MT · Invalid quantities excluded: ${chart.invalid_quantity_records} records`;
  if(key==='delivery_performance') return `Unclassified completed timeliness: ${chart.unclassified_delivered_records} · Undelivered: ${chart.undelivered_records}`;
  if(key==='tat_comparison') return `${chart.cohort_records} matched completed records · ${chart.excluded_delivered_records} completed records excluded`;
  if(key==='daily_billing_trend') return `Missing billing-date quantity: ${valueText(chart.missing_billing_date_mt)} MT · Valid quantities only`;
  if(key==='transporter_performance') return `Omitted: ${chart.omitted_records} records · Missing transporter: ${chart.unidentified_transporter_records} · Unclassified status / timeliness: ${chart.unclassified_status_records} / ${chart.unclassified_timeliness_records}`;
  return `Shown: ${valueText(chart.shown_mt)} MT · Omitted: ${valueText(chart.omitted_mt)} MT · Unidentified: ${valueText(chart.unidentified_mt)} MT`;
}
function chartDataTable(card, chart, key) {
  const details=element('details',null,'chart-data');details.append(element('summary','View chart data'));
  const table=element('table');const head=element('tr');
  const headings=key==='transporter_performance'?['Transporter',...chart.series,'Unclassified','Total']:['Category',chart.unit];
  headings.forEach(label=>head.append(element('th',label)));table.append(head);
  chart.data.forEach(item=>{
    const tr=element('tr');tr.append(element('td',item.label??dateText(item.date)));
    const values=key==='transporter_performance'?[...chart.series.map(k=>item.counts[k]),item.unclassified_records,item.total_records]:[item.value];
    values.forEach(value=>tr.append(element('td',valueText(value))));table.append(tr);
  });
  details.append(table);card.append(details);
}
export function renderPlot(card, key, chart, analysis) {
  const body=card.querySelector('.chart-body');body.replaceChildren();
  body.setAttribute('aria-label',`${chart.label}, ${chart.unit}`);
  if(chart.available===false || !chart.data.length) {
    body.append(element('div',chart.available===false?'Source dimension unavailable.':'No eligible data for this selection.','chart-empty'));return;
  }
  const numeric=chart.data.map(item=>Number(item.value??item.total_records));
  if(numeric.some(value=>!Number.isFinite(value)||Math.abs(value)>Number.MAX_VALUE/2) ||
      chart.data.some(item=>valueText(item.value??item.total_records).length>18)) {
    body.append(element('div','Values exceed browser plotting range. Exact chart data is available below.','chart-empty'));return;
  }
  if(key==='delivery_status'||key==='delivery_performance') donut(body,chart,analysis,key);
  else if(key==='tat_comparison') verticalBars(body,chart,analysis);
  else if(key==='daily_billing_trend') dailyLine(body,chart);
  else horizontalBars(body,chart,key==='transporter_performance');
}
export function renderCharts(container, analysis, onLimitChange) {
  document.body.append(document.getElementById('chart-tooltip'));
  container.replaceChildren();
  for(const [key,title,description,size] of chartDefinitions) {
    const chart=analysis.charts[key];
    const card=element('article',null,`chart-card ${size}`);card.dataset.chart=key;
    const header=element('div',null,'chart-header'),heading=element('div');heading.append(element('h3',title),element('p',description,'chart-description'));
    const actions=element('div',null,'chart-actions');
    if(['distributor_analysis','city_analysis','transporter_performance'].includes(key)) {
      const select=element('select');select.setAttribute('aria-label',`${title} limit`);select.dataset.chartLimit=key;
      for(const value of key==='transporter_performance'?[3,null]:[5,10,null]) {
        const option=element('option',value===null?'All':`Top ${value}`);option.value=value===null?'all':String(value);option.selected=chart.limit===value;select.append(option);
      }
      select.addEventListener('change',()=>onLimitChange(key,select.value==='all'?null:Number(select.value)));actions.append(select);
    }
    const expand=element('button','⛶','expand-button');expand.type='button';expand.setAttribute('aria-label',`View ${title} fullscreen`);expand.title='View fullscreen';
    expand.addEventListener('click',async()=>{
      if(document.fullscreenElement===card) {await document.exitFullscreen();return;}
      if(card.classList.contains('chart-expanded')) {card.classList.remove('chart-expanded');document.body.classList.remove('has-expanded-chart');window.dispatchEvent(new Event('resize'));return;}
      try {if(!card.requestFullscreen) throw new Error();await card.requestFullscreen();}
      catch {card.classList.add('chart-expanded');document.body.classList.add('has-expanded-chart');window.dispatchEvent(new Event('resize'));}
      expand.setAttribute('aria-label',`Exit ${title} fullscreen`);expand.title='Exit fullscreen';
    });
    actions.append(expand);header.append(heading,actions);card.append(header,element('div',null,'chart-body'),element('p',chartNote(key,chart),'chart-note'));
    container.append(card);renderPlot(card,key,chart,analysis);chartDataTable(card,chart,key);
  }
}
