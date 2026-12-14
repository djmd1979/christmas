(function(){
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  var c=document.getElementById('snow'), x=c.getContext('2d'), f=[], W, H;
  function size(){ W=c.width=innerWidth; H=c.height=innerHeight; }
  size(); addEventListener('resize', size);
  for (var i=0;i<140;i++) f.push({x:Math.random()*W, y:Math.random()*H, r:1+Math.random()*3.5,
                                  s:.4+Math.random()*1.3, d:Math.random()*6});
  (function tick(){
    x.clearRect(0,0,W,H); x.fillStyle='rgba(255,255,255,.9)'; x.beginPath();
    f.forEach(function(p){ p.y+=p.s; p.d+=.01; p.x+=Math.sin(p.d)*.6;
      if(p.y>H){p.y=-5;p.x=Math.random()*W;}
      x.moveTo(p.x,p.y); x.arc(p.x,p.y,p.r,0,6.283); });
    x.fill(); requestAnimationFrame(tick);
  })();
})();
