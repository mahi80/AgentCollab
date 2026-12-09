"""The look of the pages a visitor sees before signing in (home and pricing)."""
# ruff: noqa: E501

SHOWCASE_HEAD = ('<meta name="description" content="A team of AI agents for every client engagement: research, analysis, decks and code, with you approving what matters.">\n'
                 '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
                 '<link href="https://fonts.googleapis.com/css2?family=Figtree:wght@400;500;600;700&family=Newsreader:opsz,wght@6..72,400;6..72,500&display=swap" rel="stylesheet">')

SHOWCASE_CSS = """
:root{--night:#01071f;--deep:#0a1433;--rise:#14214a;--gold:#e9a520;--gold-hi:#f6c453;--paper:#f4f5f8;--card:#fff;
--ink:#111830;--slate:#586180;--rule:#dde1ea;--mist:#aab3cc}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;font:17px/1.6 "Figtree",system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink);background:var(--paper)}
a{color:inherit}
.serif{font-family:"Newsreader",Georgia,"Times New Roman",serif;font-weight:500;letter-spacing:-.01em}
.wrap{max-width:72rem;margin:0 auto;padding:0 1.5rem}
.top{background:var(--night);color:#fff}
.bar{display:flex;align-items:center;justify-content:space-between;gap:1rem;padding-top:1.1rem;padding-bottom:1.1rem}
.bar .mark{display:inline-flex;align-items:center;text-decoration:none;color:#fff;font-size:1.3rem}
.bar .mark img{display:block;height:44px;width:auto}
.bar nav{display:flex;align-items:center;gap:1.4rem;font-size:.95rem}
.bar nav a{text-decoration:none;color:#d7dcec}.bar nav a:hover{color:#fff}
.bar nav .in{border:1px solid rgba(233,165,32,.55);color:var(--gold-hi);padding:.42rem .95rem;border-radius:999px}
.bar nav .in:hover{background:rgba(233,165,32,.12)}
.hero{position:relative;overflow:hidden;padding:4.5rem 0 5.5rem;
background:radial-gradient(60rem 30rem at 85% -10%,rgba(233,165,32,.13),transparent 60%),var(--night)}
.hero .bolt{position:absolute;right:-6rem;top:-2rem;width:34rem;opacity:.07;pointer-events:none}
.hero-grid{display:grid;grid-template-columns:1.05fr .95fr;gap:3.5rem;align-items:center;position:relative}
.hero h1{font-size:clamp(2.4rem,4.6vw,3.9rem);line-height:1.06;margin:0 0 1.3rem;color:#fff;max-width:15ch}
.hero .lede{color:#c3c9dc;font-size:1.15rem;max-width:34rem;margin:0 0 2.2rem}
.go{display:inline-flex;align-items:center;gap:.6rem;background:var(--gold);color:var(--night);font-weight:700;
text-decoration:none;border:0;border-radius:10px;padding:.95rem 1.5rem;font-size:1.02rem;cursor:pointer;
box-shadow:0 10px 30px -12px rgba(233,165,32,.7);transition:transform .15s ease,background .15s ease}
.go:hover{background:var(--gold-hi);transform:translateY(-1px)}
.fine{color:var(--mist);font-size:.9rem;margin:1.1rem 0 0}.fine a{color:#e5e9f5}
.error{background:#3b1220;color:#ffd5d5;border-left:3px solid #ff6b6b;padding:.7rem 1rem;border-radius:6px;margin:0 0 1.5rem}
.room{margin:0;background:linear-gradient(180deg,rgba(255,255,255,.07),rgba(255,255,255,.03));border:1px solid rgba(255,255,255,.12);
border-radius:18px;padding:1.4rem 1.4rem 1.2rem;color:#e8ecf7;box-shadow:0 30px 80px -30px rgba(0,0,0,.8);
backdrop-filter:blur(6px)}
.room-head{display:flex;justify-content:space-between;align-items:baseline;gap:1rem;padding-bottom:.9rem;
border-bottom:1px solid rgba(255,255,255,.1);margin-bottom:.9rem}
.room-head b{font-size:1.05rem;color:#fff}.room-head span{color:var(--mist);font-size:.85rem}
.feed{list-style:none;margin:0;padding:0;display:grid;gap:.75rem}
.feed li{display:grid;grid-template-columns:2.1rem 1fr;gap:.75rem;align-items:start}
.who{width:2.1rem;height:2.1rem;border-radius:50%;display:grid;place-items:center;font-size:.78rem;font-weight:700;
background:var(--rise);color:#cfd6ee;border:1px solid rgba(255,255,255,.12)}
.who.you{background:var(--gold);color:var(--night);border:0}
.feed p{margin:0;font-size:.93rem;line-height:1.45}.feed small{display:block;color:var(--mist);font-size:.8rem}
.ask{margin-top:.45rem;display:flex;gap:.5rem}
.ask span{font-size:.8rem;padding:.3rem .7rem;border-radius:999px;border:1px solid rgba(255,255,255,.2)}
.ask span.yes{background:var(--gold);color:var(--night);border-color:var(--gold);font-weight:700}
.room-foot{margin:1rem 0 0;color:var(--mist);font-size:.78rem}
@media (prefers-reduced-motion:no-preference){
 .feed li{opacity:0;transform:translateY(6px);animation:in .5s ease forwards}
 .feed li:nth-child(1){animation-delay:.25s}.feed li:nth-child(2){animation-delay:.75s}
 .feed li:nth-child(3){animation-delay:1.25s}.feed li:nth-child(4){animation-delay:1.85s}
 @keyframes in{to{opacity:1;transform:none}}}
section{padding:5rem 0}
.head{max-width:40rem;margin:0 0 2.8rem}.head h2{font-size:clamp(1.8rem,3vw,2.5rem);line-height:1.15;margin:0 0 .7rem}
.head p{color:var(--slate);margin:0}
.steps{display:grid;grid-template-columns:repeat(4,1fr);gap:0;border-top:2px solid var(--ink);list-style:none;padding:0;margin:0;
counter-reset:s}
.steps li{padding:1.4rem 1.4rem 0 0;counter-increment:s}
.steps li::before{content:counter(s);display:block;font-family:"Newsreader",Georgia,serif;font-size:2.6rem;line-height:1;
color:var(--gold);margin-bottom:.8rem}
.steps h3{margin:0 0 .4rem;font-size:1.1rem}.steps p{margin:0;color:var(--slate);font-size:.95rem}
.private{background:var(--card);border-top:1px solid var(--rule);border-bottom:1px solid var(--rule)}
.pgrid{display:grid;grid-template-columns:1fr 1.4fr;gap:4rem;align-items:start}
.facts{display:grid;gap:1.6rem;margin:0;padding:0;list-style:none}
.facts li{padding-left:1.2rem;border-left:3px solid var(--gold)}.facts b{display:block;font-size:1.05rem;margin-bottom:.2rem}
.facts span{color:var(--slate);font-size:.95rem}
.close{background:var(--night);color:#fff;text-align:center;padding:4.5rem 0}
.close h2{font-size:clamp(1.8rem,3vw,2.6rem);margin:0 0 1.6rem;color:#fff}
.foot{background:var(--night);border-top:1px solid rgba(255,255,255,.08);color:var(--mist);font-size:.88rem}
.foot .wrap{display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap;padding-top:1.4rem;padding-bottom:1.6rem}
.foot nav{display:flex;gap:1.3rem}.foot a{text-decoration:none;color:var(--mist)}.foot a:hover{color:#fff}
/* pricing */
.hero.slim{padding:3.5rem 0 9.5rem}.hero.slim h1{max-width:20ch}
.plans{display:grid;grid-template-columns:repeat(3,1fr);gap:1.2rem;margin-top:-5.5rem;position:relative}
.plan{background:var(--card);border:1px solid var(--rule);border-radius:16px;padding:1.8rem 1.6rem;
box-shadow:0 24px 50px -30px rgba(1,7,31,.35);display:flex;flex-direction:column}
.plan.lead{border:2px solid var(--gold);box-shadow:0 30px 60px -28px rgba(233,165,32,.45)}
.plan h3{margin:0;font-size:1.05rem;letter-spacing:.01em}.plan .for{color:var(--slate);font-size:.9rem;margin:.2rem 0 1.2rem}
.price{font-family:"Newsreader",Georgia,serif;font-size:2.7rem;line-height:1;margin:0 0 .3rem}
.price small{font-family:"Figtree",system-ui,sans-serif;font-size:.9rem;color:var(--slate);margin-left:.3rem}
.plan ul{list-style:none;padding:0;margin:1.3rem 0 0;display:grid;gap:.65rem;border-top:1px solid var(--rule);padding-top:1.2rem}
.plan li{font-size:.94rem;display:grid;grid-template-columns:1.1rem 1fr;gap:.55rem}
.plan li::before{content:"";width:.5rem;height:.5rem;margin-top:.5rem;border-radius:50%;background:var(--gold)}
.plan .after{margin-top:auto;padding-top:1.3rem;color:var(--slate);font-size:.88rem}
.note{color:var(--slate);font-size:.92rem;max-width:46rem}
.tbl{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--rule);border-radius:14px;overflow:hidden}
.tbl th{text-align:left;font-size:.82rem;color:var(--slate);font-weight:600;padding:.85rem 1rem;border-bottom:1px solid var(--rule);
background:#fafbfc}
.tbl td{padding:.95rem 1rem;border-bottom:1px solid var(--rule);font-size:.94rem;vertical-align:middle}
.tbl tr:last-child td{border-bottom:0}.tbl td.num{font-variant-numeric:tabular-nums;white-space:nowrap}
.meter{display:flex;align-items:center;gap:.7rem}.meter i{display:block;height:.45rem;border-radius:999px;background:var(--gold);
min-width:.45rem}.meter b{font-variant-numeric:tabular-nums;min-width:2.6rem}
.modes{display:grid;grid-template-columns:repeat(3,1fr);gap:1.2rem}
.mode{border-top:2px solid var(--ink);padding-top:1rem}.mode h3{margin:0 0 .35rem}.mode p{margin:0 0 .7rem;color:var(--slate);font-size:.94rem}
.mode code{font-size:.8rem;background:#eceef4;padding:.2rem .45rem;border-radius:5px;word-break:break-all}
.split{display:grid;grid-template-columns:1fr 1.4fr;gap:4rem}
details{border-bottom:1px solid var(--rule);padding:1rem 0}details:first-of-type{border-top:1px solid var(--rule)}
summary{cursor:pointer;font-weight:600;list-style:none;display:flex;justify-content:space-between;gap:1rem}
summary::-webkit-details-marker{display:none}summary::after{content:"+";color:var(--gold);font-size:1.3rem;line-height:1}
details[open] summary::after{content:"\\2212"}details p{color:var(--slate);margin:.6rem 0 0}
:focus-visible{outline:3px solid var(--gold);outline-offset:3px;border-radius:4px}
@media (max-width:900px){.hero-grid,.pgrid,.split{grid-template-columns:1fr;gap:2.5rem}.plans,.modes{grid-template-columns:1fr}
.steps{grid-template-columns:1fr 1fr;row-gap:1.5rem}.hero{padding:3rem 0 4rem}.bar nav .hide{display:none}}
@media (max-width:540px){.steps{grid-template-columns:1fr}section{padding:3.5rem 0}.tbl th:nth-child(4),.tbl td:nth-child(4){display:none}}
"""

BOLT = ('<svg class="bolt" viewBox="0 0 200 240" aria-hidden="true"><path d="M118 0 30 138h62l-20 102 98-150h-64z" '
        'fill="none" stroke="#e9a520" stroke-width="2"/></svg>')
