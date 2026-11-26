import http from 'k6/http';
import {check} from 'k6';
import {Rate} from 'k6/metrics';
const base=__ENV.SCREENER_BASE_URL || 'http://127.0.0.1:8080/api/v1';
const errors=new Rate('screen_errors');
export const options={scenarios:{screens:{executor:'constant-arrival-rate',rate:20,timeUnit:'1s',duration:'4s',preAllocatedVUs:6,maxVUs:24,exec:'screen'},
 patches:{executor:'constant-arrival-rate',rate:5,timeUnit:'1s',preAllocatedVUs:1,maxVUs:1,duration:'4s',startTime:'5s',exec:'patch'}},thresholds:{
 'http_req_duration{route:screen}':['p(95)<200'],'http_req_duration{route:patch}':['p(95)<300'],screen_errors:['rate==0']}};
const screenDsl={clauses:[{id:'c1',group:'c1',label:'ROE',any_of:[{kind:'compare',metric:'roe',op:'gte',value:15}]}],limit:20};
function post(path,payload,headers,route){return http.post(base+path,JSON.stringify(payload),{headers:{'Content-Type':'application/json',...headers},tags:{route}})}
export function setup(){const a=post('/auth/demo',{},{} ,'setup');if(a.status!==201)throw new Error('Fixture demo login failed');
 const headers={'X-CSRF-Token':a.json('csrf_token'),Cookie:'sid='+a.cookies.sid[0].value};
 const tok=post('/tokens',{name:'Load check',scope:'read_write'},headers,'setup');if(tok.status!==201)throw new Error('Token creation failed');
 const auth={Authorization:'Bearer '+tok.json('token')};const c=post('/conversations',{},auth,'setup');
 return {auth,conversation:c.json('id'),headers};}
export function screen(s){const r=post('/screens/run',{screen:screenDsl,page_size:10},s.auth,'screen');errors.add(!check(r,{valid:r=>r.status===200&&r.json('total')>0}));}
export function patch(s){const r=post('/conversations/'+s.conversation+'/patch',{patches:[{op:'set_limit',limit:10}]},s.auth,'patch');errors.add(!check(r,{updated:r=>r.status===200}));}
export function teardown(s){http.del(base+'/auth/me',null,{headers:s.headers});}
