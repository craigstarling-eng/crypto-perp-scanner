"""Phone-size screenshots of the app (Binance bots tab, its Compare view and a bot page), with large text on. Run by the Shots workflow; output in shots/."""
import time, subprocess, sys, os
from playwright.sync_api import sync_playwright
srv = subprocess.Popen([sys.executable, "-m", "http.server", "8765", "-d", "docs"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(1.5)
os.makedirs("shots", exist_ok=True); errs = []
with sync_playwright() as p:
    b = p.chromium.launch()
    for look in ["glass"]:
        ctx = b.new_context(viewport={"width":412,"height":915}, device_scale_factor=2, is_mobile=True, has_touch=True)
        ctx.add_init_script(f"if(!sessionStorage.getItem('seeded')){{ localStorage.clear(); localStorage.setItem('ps_cleanup_v62','1'); localStorage.setItem('ps_look','{look}'); localStorage.setItem('ps_view','bn'); sessionStorage.setItem('seeded','1'); }}")
        pg = ctx.new_page(); pg.on("pageerror", lambda e: errs.append(look+": "+str(e)))
        pg.goto("http://localhost:8765/index.html")
        try:
            pg.wait_for_selector("#v-bn [data-bot]", timeout=90000)
        except Exception as e:
            errs.append(look+": no bots "+str(e))
        pg.wait_for_timeout(2500)
        sw = pg.evaluate("document.documentElement.scrollWidth"); errs += [f"page wider than screen: {sw}"] if sw > 412 else []
        pg.screenshot(path=f"shots/{look}_1bn.png")
        pg.click('#v-bn [data-mds="compare"]'); pg.wait_for_timeout(1500)
        sw = pg.evaluate("document.documentElement.scrollWidth"); errs += [f"compare wider than screen: {sw}"] if sw > 412 else []
        el = pg.query_selector("#v-bn table")
        if el: el.scroll_into_view_if_needed(); pg.wait_for_timeout(500)
        pg.screenshot(path=f"shots/{look}_2compare.png")
        pg.click('#v-bn [data-mds="score"]'); pg.wait_for_timeout(1500)
        t = pg.query_selector('#v-bn [data-bot]')
        if t:
            t.click(); pg.wait_for_timeout(2500); pg.screenshot(path=f"shots/{look}_3botpage.png")
        pg.evaluate("document.querySelector('#sheet').classList.remove('show')"); pg.wait_for_timeout(500); pg.click('nav button[data-v="model"]'); pg.wait_for_timeout(4000)
        sw = pg.evaluate("document.documentElement.scrollWidth"); errs += [f"model wider than screen: {sw}"] if sw > 412 else []
        pg.screenshot(path=f"shots/{look}_4model.png")
        ctx.close()
    b.close()
srv.terminate()
open("shots/errors.txt","w").write("\n".join(errs) or "none")
print("errors:", errs[:10])
