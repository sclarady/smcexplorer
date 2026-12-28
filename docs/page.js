var colors=[["Yellow", "#f9bd30", "#e19d00"], ["Orange", "#eb6637", "#e95420"], ["Red", "#e25252", "#bf4b4b"], ["Pink", "#f06292", "#d2447a"], ["Violet", "#7e57c2", "#5d399b"], ["Blue", "#5294e2", "#4877b1"], ["Cyan", "#00bcd4", "#0096aa"], ["Teal", "#16a085", "#12806a"], ["Green", "#87b158", "#60924b"], ["Grey", "#8e8e8e", "#727272"]],
    signs=[["Star", "M24 20.500l2.600 5.300 5.900.9-4.200 4.100 1 5.800-5.300-2.700-5.300 2.700 1-5.800-4.200-4.100 5.900-.9z"], ["Heart", "M24 36.500l-7-7c-2-2.200-1.600-5.500.8-6.900 2.200-1.300 4.700-.5 6.200 1.500 1.500-2 4-2.800 6.200-1.500 2.400 1.400 2.800 4.700.8 6.900z"], ["Car", "M16 29l2-5.500c.3-.9 1-1.500 2-1.500h8c1 0 1.700.6 2 1.500l2 5.500c1 .3 1.500 1 1.500 2v4H31v1.700h-3V35h-8v1.700h-3V35h-2.500v-4c0-1 .5-1.700 1.500-2zM19 28.500h10l-1.500-4h-7z"], ["Games", "M19 23h10c3.500 0 5 3 5.500 7 .4 3-.6 5-2.300 5-1.800 0-2.700-3-4.200-3h-8c-1.500 0-2.400 3-4.200 3-1.700 0-2.700-2-2.300-5 .5-4 2-7 5.500-7zM18.700 25.500v1.700H17v1.600h1.700v1.700h1.600v-1.700H22v-1.600h-1.700v-1.700zM28.500 26.500v3h3v-3z"], ["Lock", "M18 28v-2a6 6 0 0 1 12 0v2h1c.6 0 1 .4 1 1v7c0 .6-.4 1-1 1H17c-.6 0-1-.4-1-1v-7c0-.6.4-1 1-1zM20.500 28h7v-2a3.500 3.500 0 0 0-7 0z"], ["Plain", ""]];
document.querySelectorAll(".cmd button").forEach(function(b){b.addEventListener("click",function(){
  var c=b.parentNode.querySelector("code"),say=function(t){b.textContent=t;setTimeout(function(){b.textContent="Copy"},1800)};
  var pick=function(){getSelection().selectAllChildren(c);say("Selected")};
  if(navigator.clipboard)navigator.clipboard.writeText(c.textContent).then(function(){say("Copied")},pick);else pick();
})});
function choose(group,button){group.querySelectorAll("button").forEach(function(p){p.setAttribute("aria-pressed",String(p===button))})}
var alts={light:"The SMC Explorer window with colored folders, places on the left and a preview on the right",dark:"The same window in the dark theme","this-pc":"This PC, showing three drives with bars for how full they are, and your own folders",extract:"The Details view with a ZIP file selected and the Extract button at the top"},
    shot=document.getElementById("shot"),pick=document.querySelector(".pick");
pick.querySelectorAll("button").forEach(function(b){b.addEventListener("click",function(){shot.src="assets/"+b.dataset.s+".webp";shot.alt=alts[b.dataset.s];choose(pick,b)})});
var now={color:"Yellow",sign:"Star"},folder=document.getElementById("folder");
function tell(){folder.setAttribute("aria-label",now.color+" folder"+(now.sign==="Plain"?"":" with symbol: "+now.sign))}
function make(where,list,draw,each){var g=document.querySelector(where);list.forEach(function(x,i){
  var b=document.createElement("button");b.type="button";each(b,x);b.setAttribute("aria-pressed",String(i===0));
  b.addEventListener("click",function(){draw(x);choose(g,b);tell()});g.appendChild(b)});draw(list[0])}
make(".dots",colors,function(x){document.getElementById("front").setAttribute("fill",x[1]);document.getElementById("back").setAttribute("fill",x[2]);now.color=x[0]},
  function(b,x){b.style.setProperty("--c",x[1]);b.setAttribute("aria-label",x[0]);b.title=x[0]});
make(".signs",signs,function(x){document.getElementById("sign").setAttribute("d",x[1]);now.sign=x[0]},function(b,x){b.textContent=x[0]});
tell();
