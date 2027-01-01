// A simulated Home Assistant. Keys and ids follow the source of the integrations, some entity ids are German on purpose.
const entities={},states={};
export const devices={
 bambu:{id:'bambu',manufacturer:'Bambu Lab',model:'P1S',name:'P1S_TEST',name_by_user:'Bambu P1S'},
 ams:{id:'ams',manufacturer:'Bambu Lab',model:'AMS',name:'AMS 1',name_by_user:null},
 core:{id:'core',manufacturer:'Prusa Research',model:'CoreOne',name:'CoreOne 1001',name_by_user:null},
 xl:{id:'xl',manufacturer:'Prusa Research',model:'XL',name:'XL 1002',name_by_user:null},
 mk35:{id:'mk35',manufacturer:'Prusa Research',model:'MK3.5',name:'MK3.5',name_by_user:null},
 voron:{id:'voron',manufacturer:'moonraker',model:'moonraker',name:'Voron 2.4',name_by_user:null},
 octo:{id:'octo',manufacturer:'OctoPrint',model:null,name:'OctoPrint',name_by_user:null},
 lamp:{id:'lamp',manufacturer:'Signify',model:'Hue',name:'Lamp',name_by_user:null}};
const e=(dev,pl,id,tk,state,attributes={})=>{entities[id]={entity_id:id,device_id:dev,platform:pl,translation_key:tk,labels:[]};states[id]={entity_id:id,state:String(state),attributes}};
const T={device_class:'temperature',unit_of_measurement:'°C'},P={unit_of_measurement:'%'},du=u=>({device_class:'duration',unit_of_measurement:u}),TS={device_class:'timestamp'};
const in2h=new Date(Date.now()+83*6e4).toISOString();
let b=(id,k,s,a)=>e('bambu','bambu_lab',id,k,s,a);
b('sensor.p1s_druckstatus','print_status','running');b('sensor.p1s_fortschritt','print_progress',42,P);b('sensor.p1s_mdl','model_download_percentage',100,P);b('sensor.p1s_duese','nozzle_temp',219.6,T);b('sensor.p1s_ziel_duese','target_nozzle_temp',220,T);b('sensor.p1s_bett','bed_temp',55,T);b('sensor.p1s_ziel_bett','target_bed_temp',55,T);b('sensor.p1s_kammer','chamber_temp',31,T);b('sensor.p1s_rest','remaining_time',1.38,du('h'));b('sensor.p1s_ende','end_time',in2h,TS);b('sensor.p1s_auftrag','subtask_name','Bracket v3 long.3mf');b('sensor.p1s_schicht','current_layer',87);b('sensor.p1s_schichten','total_layers',210);b('button.p1s_druck_pausieren','pause','unknown');b('button.p1s_druck_fortsetzen','resume','unavailable');b('button.p1s_druck_stoppen','stop','unknown');b('camera.p1s_kamera','camera','idle');
e('ams','bambu_lab','sensor.ams_temp','ams_temp',25,T);
const c=(id,k,s,a)=>e('core','prusa_connect',id,k,s,a);
c('sensor.core_state','state','finished');c('sensor.core_progress','progress','unknown',P);c('sensor.core_nozzle','nozzle_temperature',26,T);c('number.core_nozzle_target','nozzle_target_temperature',0,{unit_of_measurement:'°C'});c('sensor.core_bed','bed_temperature',23.8,T);c('sensor.core_time','time_remaining','unknown',du('min'));c('sensor.core_file','job_name','unknown');c('button.core_pause','pause','unavailable');c('button.core_resume','resume','unavailable');c('button.core_stop','stop','unavailable');
const x=(id,k,s,a)=>e('xl','prusa_connect',id,k,s,a);
x('sensor.xl_state','state','paused');x('sensor.xl_progress','progress',7,P);for(const i of[1,2,3,4,5]){x(`binary_sensor.xl_1002_serial_tool_${i}_active`,'active',i==2?'on':'off');x(`binary_sensor.xl_tool_${i}_hardened_nozzle`,'nozzle_hardened','off');x(`sensor.xl_tool_${i}_nozzle_temperature`,'nozzle_temperature',i==2?215:i==4?240:29+i,T);x(`number.xl_tool_${i}_nozzle_target_temperature`,'nozzle_target_temperature',i==2?215:0,{unit_of_measurement:'°C'})}[['PLA'],['PETG'],[''],['PC-CF'],['TPU']].forEach(([m],i)=>x(`sensor.xl_tool_${i+1}_material`,'material',m||'unknown'));x('sensor.xl_bed','bed_temperature',60,T);x('sensor.xl_rest','time_remaining',2000,du('min'));x('button.xl_pause','pause','unavailable');x('button.xl_resume','resume','unknown');x('button.xl_stop','stop','unknown');
const k3=(id,k,s,a)=>e('mk35','prusa_connect',id,k,s,a);
k3('sensor.mk_status','state','printing',{build_volume_x:250,build_volume_y:210,build_volume_z:210});k3('sensor.mk_fortschritt','progress',42,P);k3('sensor.mk_duse','nozzle_temperature',240,T);k3('number.mk_duse_ziel','nozzle_target_temperature',240,{unit_of_measurement:'°C'});k3('sensor.mk_bett','bed_temperature',85,T);k3('sensor.mk_rest','time_remaining',117,du('min'));k3('sensor.mk_datei','job_name','block.bgcode');k3('sensor.mk_z','axis_z',19.2,{unit_of_measurement:'mm'});k3('button.mk_pause','pause','unknown');k3('button.mk_fortsetzen','resume','unavailable');k3('button.mk_stopp','stop','unknown');k3('camera.mk','camera','idle');
const v=(id,k,s,a)=>e('voron','moonraker',id,k,s,a);
v('sensor.voron_state','state','ready');v('sensor.voron_print_state','print_state','standby');v('sensor.voron_progress','progress',0,P);v('sensor.voron_extruder_temperature','heater_temperature',24,T);v('sensor.voron_heater_bed_temperature','bed_temperature',23,T);v('number.voron_extruder_target','named_target',0,{unit_of_measurement:'°C'});v('number.voron_heater_bed_target','bed_target',0,{unit_of_measurement:'°C'});v('button.voron_emergency_stop','emergency_stop','unknown');v('button.voron_macro_cancel_print','macro','unknown');v('button.voron_cancel_print','cancel_print','unknown');v('button.voron_pause','pause_print','unknown');v('camera.voron_thumbnail','thumbnail','idle');v('camera.voron_webcam',undefined,'idle');
const o=(id,k,s,a)=>e('octo','octoprint',id,k,s,a);
o('sensor.octoprint_current_state','status','operational');o('sensor.octoprint_job_percentage',undefined,0,P);o('sensor.octoprint_actual_tool0_temp',undefined,22,T);o('sensor.octoprint_target_tool0_temp',undefined,0,T);o('sensor.octoprint_actual_bed_temp',undefined,22,T);o('sensor.octoprint_target_bed_temp',undefined,0,T);o('sensor.octoprint_estimated_finish_time',undefined,'unknown',TS);o('sensor.octoprint_current_file','file_name','unknown');o('button.octoprint_pause_job',undefined,'unknown');o('button.octoprint_resume_job',undefined,'unknown');o('button.octoprint_stop_job',undefined,'unknown');
e('lamp','hue','light.lamp',undefined,'on');
const mm={device_class:'distance',unit_of_measurement:'mm'};
for(const[a,v]of Object.entries({x:125,y:110,z:0.2})){c('sensor.coreone_1001_'+a+'_position','axis_'+a,v,mm);x('sensor.xl_1002_'+a+'_position','axis_'+a,v,mm);v0(a,v)}
function v0(a,w){e('voron','moonraker','sensor.voron_toolhead_position_'+a,'toolhead_position_'+a,w,mm)}
export const hass={devices,entities,states,locale:{language:'en'}};
