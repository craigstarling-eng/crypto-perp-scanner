"""Phone-size screenshots of the app in each look, for picking one. Run by the Shots workflow; output in shots/."""
import time, subprocess, sys, os
from playwright.sync_api import sync_playwright
srv = subprocess.Popen([sys.executable, "-m", "http.server", "8765", "-d", "docs"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(1.5)
os.makedirs("shots", exist_ok=True); errs = []
with sync_playwright() as p:
    b = p.chromium.launch()
    for look in ["glass", "carbon"]:
        ctx = b.new_context(viewport={"width":412,"height":915}, device_scale_factor=2, is_mobile=True, has_touch=True)
        ctx.add_init_script(f"if(!sessionStorage.getItem('seeded')){{ localStorage.clear(); localStorage.setItem('ps_cleanup_v62','1'); localStorage.setItem('ps_look','{look}'); localStorage.setItem('ps_view','daily'); sessionStorage.setItem('seeded','1'); }}")
        pg = ctx.new_page(); pg.on("pageerror", lambda e: errs.append(look+": "+str(e)))
        pg.goto("http://localhost:8765/index.html")
        try:
            pg.wait_for_selector("#v-daily [data-bot]", timeout=90000)
        except Exception as e:
            errs.append(look+": no bots "+str(e))
        pg.wait_for_timeout(2500)
        pg.screenshot(path=f"shots/{look}_1daily.png"); pg.click('nav button[data-v="today"]'); pg.wait_for_timeout(2500); pg.screenshot(path=f"shots/{look}_0today.png"); pg.click('nav button[data-v="daily"]'); pg.wait_for_timeout(1500)
        pg.click('nav button[data-v="score"]'); pg.wait_for_timeout(2500)
        pg.screenshot(path=f"shots/{look}_2score.png")
        t = pg.query_selector('#v-score [data-bot]')
        if t:
            t.click(); pg.wait_for_timeout(2500); pg.screenshot(path=f"shots/{look}_3botpage.png")
        ctx.close()
    b.close()
srv.terminate()
open("shots/errors.txt","w").write("\n".join(errs) or "none")
print("errors:", errs[:10])
