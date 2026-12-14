(function(){
  var icons=['🎁','🎄','⭐','❄️','🔔','🦌','🎅'];
  for (var i=0;i<40;i++){ var s=document.createElement('span'); s.textContent=icons[i%icons.length];
    s.style.cssText='position:fixed;z-index:50;pointer-events:none;font-size:'+(20+Math.random()*24)+'px;left:'+
      (Math.random()*100)+'vw;top:-40px;transition:transform '+(2+Math.random()*2)+'s ease-in, opacity 1s 3s;';
    document.body.appendChild(s);
    (function(s){ setTimeout(function(){ s.style.transform='translateY('+(innerHeight+80)+'px) rotate('+(Math.random()*720-360)+'deg)'; s.style.opacity=0; },50); })(s);
  }
})();
