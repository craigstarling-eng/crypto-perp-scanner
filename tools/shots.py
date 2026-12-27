"""Phone-size screenshots of every tab, for checking the look. Run by the Shots workflow; output in shots/."""
import json, time, subprocess, sys, os
from playwright.sync_api import sync_playwright
now = int(time.time())
strats = [
 {"id":"s1","name":"2027 Both: Trend Longs Top 30","cfg":{"style":"rule","tf":"1D","need":3,"tech":1,"oi":0,"fu":0,"fg":0,"A":0,"btc":0,"vol":0,"minScore":0,"perDay":0,"exit":"st","dir":"long","coins":30,"mkt":0,"stab":0,"maxOpen":5,"fee":0.1,"risk":1},"made":now,"dep":now-86400*3,"start":1000,"paused":None},
 {"id":"s7","name":"4hr Target Back Door Exit","cfg":{"style":"rule","tf":"4H","need":3,"dir":"both","coins":100,"tech":0,"oi":0,"fu":0,"fg":0,"A":0,"btc":0,"vol":0,"exit":"targets","risk":2,"maxOpen":5,"fee":0.1,"minScore":0,"perDay":0,"mkt":0,"stab":0},"made":now,"dep":now-86400*2,"start":1000,"paused":None,"live":now-3600},
 {"id":"b1","name":"Breakout 20-day Firm Grip","cfg":{"style":"break20","dir":"both","coins":100,"risk":3,"maxOpen":5,"tf":"1D","exit":"safer"},"made":now,"dep":None,"paused":None}]
real = [{"id":"r1","sym":"FET","side":"SHORT","tf":"4H","entry":0.078,"stop":0.081,"tp1":0.074,"size":100,"lev":10,"t":now-7200,"src":"s7","auto":True,"confirmed":False},
 {"id":"r2","sym":"BTC","side":"LONG","tf":"1D","entry":90000,"stop":88000,"size":200,"lev":5,"t":now-86400*2,"src":"manual","confirmed":True,"closed":now-3600,"exitPx":91500}]
srv = subprocess.Popen([sys.executable, "-m", "http.server", "8765", "-d", "docs"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(1.5)
os.makedirs("shots", exist_ok=True); errs = []
with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width":412,"height":915}, device_scale_factor=2, is_mobile=True, has_touch=True)
    ctx.add_init_script(f"localStorage.setItem('ps_fix_27dec','1'); if(!localStorage.getItem('ps_strats')) localStorage.setItem('ps_strats', {json.dumps(json.dumps(strats))}); if(!localStorage.getItem('ps_real')) localStorage.setItem('ps_real', {json.dumps(json.dumps(real))});")
    pg = ctx.new_page(); pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("console", lambda m: errs.append("console "+m.text) if m.type=="error" else None)
    pg.goto("http://localhost:8765/index.html"); pg.wait_for_timeout(4000)
    for v in ["setups","board","hist","lab","bots"]:
        pg.click(f'nav button[data-v="{v}"]'); pg.wait_for_timeout(3000)
        pg.screenshot(path=f"shots/{v}_top.png")
        pg.screenshot(path=f"shots/{v}_full.png", full_page=True)
    # bot page and a rating sheet
    pg.click('nav button[data-v="bots"]'); pg.wait_for_timeout(1500)
    t = pg.query_selector('.card[data-bot="s1"]')
    if t: t.click(); pg.wait_for_timeout(1500); pg.screenshot(path="shots/botpage.png")
    b.close()
srv.terminate()
open("shots/errors.txt","w").write("\n".join(errs) or "none")
print("errors:", errs[:10])
