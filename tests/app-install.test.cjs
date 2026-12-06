const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
function install(standalone=false){
 const events={},nodes={};let registrations=0;
 const document={querySelector(id){return nodes[id]??= {hidden:false,opened:false,handlers:{},addEventListener(k,f){this.handlers[k]=f},showModal(){this.opened=true},close(){this.opened=false}}}};
 const window={isSecureContext:true,matchMedia:()=>({matches:standalone}),addEventListener(k,f){events[k]=f}};
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../static/app-install.js'),'utf8'),{window,document,navigator:{serviceWorker:{register(){registrations++;return Promise.resolve()}}}});
 return {nodes,events,registrations};
}
test('manual installation help works without browser prompt',async()=>{
 const {nodes,registrations}=install();assert.equal(registrations,1);
 await nodes['#install-app'].handlers.click();assert.equal(nodes['#install-dialog'].opened,true);
 nodes['#close-install'].handlers.click();assert.equal(nodes['#install-dialog'].opened,false);
});
test('native installation prompt is consumed and installed app hides action',async()=>{
 const {nodes,events}=install();let prompts=0,prevented=false;
 events.beforeinstallprompt({preventDefault(){prevented=true},prompt:async()=>{prompts++},userChoice:Promise.resolve({outcome:'accepted'})});
 await nodes['#install-app'].handlers.click();assert.equal(prompts,1);assert.equal(prevented,true);
 events.appinstalled();assert.equal(nodes['#install-app'].hidden,true);
 assert.equal(install(true).nodes['#install-app'].hidden,true);
});
test('worker does not intercept API requests or cache private responses',async()=>{
 const events={};let calls=0;
 const context={self:{location:{origin:'https://study.example'},addEventListener(k,f){events[k]=f}},URL,Response,fetch:async()=>{calls++;throw Error('offline')}};
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../static/service-worker.js'),'utf8'),context);
 events.fetch({request:{method:'GET',mode:'cors',url:'https://study.example/api/courses'},respondWith(){assert.fail('private API intercepted')}});
 assert.equal(calls,0);
 let response;
 events.fetch({request:{method:'GET',mode:'navigate',url:'https://study.example/'},respondWith(p){response=p}});
 const offline=await response;assert.equal(offline.status,503);assert.equal(offline.headers.get('Cache-Control'),'no-store');
 assert.match(await offline.text(),/서버에 연결할 수 없습니다/);
});
