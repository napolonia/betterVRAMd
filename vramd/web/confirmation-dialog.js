(() => {
  "use strict";
  function createConfirmationDialog(doc) {
    const overlay=doc.getElementById("confirmation-modal"), dialog=doc.getElementById("confirmation-dialog");
    const title=doc.getElementById("confirmation-title"), message=doc.getElementById("confirmation-message");
    const cancelButton=doc.getElementById("confirmation-cancel"), confirmButton=doc.getElementById("confirmation-ok");
    let pending=null;
    if(!overlay||!dialog||!title||!message||!cancelButton||!confirmButton)throw new Error("The confirmation dialog markup is incomplete.");
    function focusableElements(){return [...dialog.querySelectorAll("button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex='-1'])")].filter(el=>!el.hidden&&el.getClientRects().length>0);}
    function settle(confirmed){
      if(!pending)return;
      const current=pending; pending=null; overlay.hidden=true; confirmButton.classList.remove("danger");
      current.resolve(Boolean(confirmed));
      if(current.returnFocus&&current.returnFocus.isConnected)current.returnFocus.focus();
    }
    function confirm(text,options={}){
      if(pending)return Promise.resolve(false);
      const returnFocus=doc.activeElement;
      title.textContent=options.title||"Please confirm"; message.textContent=String(text??"");
      cancelButton.textContent=options.cancelLabel||"Cancel"; confirmButton.textContent=options.confirmLabel||"OK";
      confirmButton.classList.toggle("danger",options.tone==="danger"); overlay.hidden=false;
      const promise=new Promise(resolve=>{pending={resolve,returnFocus};});
      cancelButton.focus(); return promise;
    }
    cancelButton.addEventListener("click",()=>settle(false));
    confirmButton.addEventListener("click",()=>settle(true));
    overlay.addEventListener("click",event=>{if(event.target===overlay)settle(false);});
    doc.addEventListener("keydown",event=>{
      if(!pending)return;
      if(event.key==="Escape"){event.preventDefault();settle(false);return;}
      if(event.key!=="Tab")return;
      const focusable=focusableElements();
      if(!focusable.length){event.preventDefault();dialog.focus();return;}
      const first=focusable[0],last=focusable[focusable.length-1];
      if(event.shiftKey&&(doc.activeElement===first||!dialog.contains(doc.activeElement))){event.preventDefault();last.focus();}
      else if(!event.shiftKey&&(doc.activeElement===last||!dialog.contains(doc.activeElement))){event.preventDefault();first.focus();}
    });
    return {confirm};
  }
  if(typeof module!=="undefined"&&module.exports)module.exports={createConfirmationDialog};
  if(typeof window!=="undefined"&&window.document)window.betterVRAMdConfirmation=createConfirmationDialog(window.document);
})();
