/* 서면 클리닉 브리프 위젯 설치 스크립트: <script src=".../embed.js" data-card="today"></script> */
(function(){
var me=document.currentScript,card=(me&&me.getAttribute('data-card'))||'today',base=me.src.replace(/embed\.js.*$/,'');
var f=document.createElement('iframe');var bd=me.getAttribute('data-board');f.src=base+'widget.html?card='+encodeURIComponent(card)+(bd?'&board='+encodeURIComponent(bd):'');f.title='서면 클리닉 브리프';f.loading='lazy';
f.style.cssText='border:0;width:100%;max-width:380px;height:'+(card==='today'?340:230)+'px;background:transparent;display:block';
me.parentNode.insertBefore(f,me.nextSibling);
window.addEventListener('message',function(e){var d=e.data;if(d&&d.brief==='h'&&e.source===f.contentWindow&&d.card===card)f.style.height=Math.ceil(d.height)+'px'});
})();
