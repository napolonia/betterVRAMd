"use strict";
const test=require("node:test"),assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path");
const {createConfirmationDialog}=require("../vramd/web/confirmation-dialog.js");
class FakeElement{
 constructor(){this.hidden=false;this.textContent="";this.listeners=new Map();this.classList={toggle(){},remove(){}};this.isConnected=true;this.focusCount=0;}
 addEventListener(n,fn){const a=this.listeners.get(n)||[];a.push(fn);this.listeners.set(n,a);}
 dispatch(n,event={}){for(const fn of this.listeners.get(n)||[])fn({target:this,preventDefault(){},...event});}
 focus(){this.focusCount++;this.ownerDocument.activeElement=this;}
 getClientRects(){return [{}];} querySelectorAll(){return this.focusables||[];} contains(el){return (this.focusables||[]).includes(el);}
}
function harness(){
 const elements=new Map(),doc={activeElement:null,listeners:new Map(),
  getElementById(id){if(!elements.has(id)){const el=new FakeElement();el.ownerDocument=doc;elements.set(id,el);}return elements.get(id);},
  addEventListener(n,fn){const a=this.listeners.get(n)||[];a.push(fn);this.listeners.set(n,a);},
  dispatch(n,event){for(const fn of this.listeners.get(n)||[])fn({preventDefault(){},...event});}};
 ["confirmation-modal","confirmation-dialog","confirmation-title","confirmation-message","confirmation-cancel","confirmation-ok"].forEach(id=>doc.getElementById(id));
 doc.getElementById("confirmation-dialog").focusables=[doc.getElementById("confirmation-cancel"),doc.getElementById("confirmation-ok")];
 const trigger=new FakeElement();trigger.ownerDocument=doc;doc.activeElement=trigger;
 return {doc,elements,trigger,api:createConfirmationDialog(doc)};
}
test("OK confirms explicitly and focus returns to the invoking control",async()=>{
 const {api,elements,trigger}=harness(),promise=api.confirm("Delete this item?",{title:"Delete item",confirmLabel:"Delete",tone:"danger"});
 assert.equal(elements.get("confirmation-modal").hidden,false);assert.equal(elements.get("confirmation-title").textContent,"Delete item");
 assert.equal(elements.get("confirmation-message").textContent,"Delete this item?");assert.equal(elements.get("confirmation-ok").textContent,"Delete");
 assert.equal(elements.get("confirmation-cancel").focusCount,1);elements.get("confirmation-ok").dispatch("click");
 assert.equal(await promise,true);assert.equal(elements.get("confirmation-modal").hidden,true);assert.equal(trigger.focusCount,1);
});
test("Cancel, Escape, and backdrop dismissal resolve false",async()=>{
 for(const mode of ["button","escape","backdrop"]){const {api,doc,elements}=harness(),promise=api.confirm("Continue?");
  if(mode==="button")elements.get("confirmation-cancel").dispatch("click");
  if(mode==="escape")doc.dispatch("keydown",{key:"Escape"});
  if(mode==="backdrop")elements.get("confirmation-modal").dispatch("click",{target:elements.get("confirmation-modal")});
  assert.equal(await promise,false,mode);assert.equal(elements.get("confirmation-modal").hidden,true);}
});
test("Tab and Shift+Tab remain inside the dialog",()=>{
 const {api,doc,elements}=harness();void api.confirm("Stay in this dialog");
 const cancel=elements.get("confirmation-cancel"),ok=elements.get("confirmation-ok");doc.activeElement=ok;
 doc.dispatch("keydown",{key:"Tab"});assert.equal(cancel.focusCount,2);doc.activeElement=cancel;
 doc.dispatch("keydown",{key:"Tab",shiftKey:true});assert.equal(ok.focusCount,1);
});
test("all eleven WebUI confirmation sites use the reusable dialog",()=>{
 const root=path.join(__dirname,"..","vramd","web"),app=fs.readFileSync(path.join(root,"app.js"),"utf8");
 const html=fs.readFileSync(path.join(root,"index.html"),"utf8"),css=fs.readFileSync(path.join(root,"style.css"),"utf8");
 assert.doesNotMatch(app,/window\.confirm\s*\(/);assert.equal((app.match(/betterVRAMdConfirmation\.confirm\s*\(/g)||[]).length,11);
 assert.match(html,/confirmation-dialog[\s\S]*?role="dialog"[\s\S]*?aria-modal="true"/);assert.match(html,/confirmation-dialog\.js/);
 assert.match(css,/\.confirmation-modal-dialog/);assert.match(css,/prefers-reduced-motion: reduce/);
});
