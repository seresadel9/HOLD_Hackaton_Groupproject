"""Browser click-through of index.html against a running backend (optional: needs `pip install playwright`
and `python -m playwright install chromium`; not part of requirements.txt).

Start the backend first, with the origin check matching this port:
    PUBLIC_API_BASE_URL=http://127.0.0.1:8766 uvicorn src.gpa.api.main:app --port 8766 --workers 1
then:  python evals/ui_browser_check.py
"""
import time, httpx
from playwright.sync_api import sync_playwright
B = "http://127.0.0.1:8766"
for _ in range(60):
    try:
        if httpx.get(B + "/health").status_code == 200: break
    except Exception: time.sleep(0.5)
errors, results = [], []
def ok(label, cond): results.append(cond); print(("PASS " if cond else "FAIL ") + label)
with sync_playwright() as p:
    page = p.chromium.launch().new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.on("dialog", lambda d: (errors.append("DIALOG: " + d.message), d.dismiss()))
    page.goto(B + "/")
    page.wait_for_function("typeof token !== 'undefined' && token", timeout=15000)
    page.get_by_role("button", name="Run analysis").first.click()
    page.wait_for_selector(".contrib-row", timeout=30000); ok("analysis renders the dashboard", True)
    page.click('[data-tab="nudge"]')
    chips = page.locator('[data-action="switch-member"]'); ok(f"member chips use data-action ({chips.count()})", chips.count() > 0)
    chips.nth(0).click(); ok("clicking a member chip switches the chat member", "active" in chips.nth(0).get_attribute("class"))
    chips.last.click()
    def chat(text, wait_for):
        n = page.locator(".msg.agent").count()
        page.fill("#chatInputField", text); page.keyboard.press("Enter")
        page.wait_for_function(f"document.querySelectorAll('.msg.agent').length > {n}", timeout=90000)
        page.wait_for_timeout(500)
        return page.locator(".msg.agent").last.inner_text()
    reply = chat("I worked on the slides, not code", None); ok("chat reply arrives: " + reply[:70].replace("\n", " "), bool(reply))
    page.wait_for_selector('[data-action="confirm-note"]', timeout=15000)
    page.click('[data-action="confirm-note"]')
    page.wait_for_selector('[data-action="ask-teammates"]', timeout=15000); ok("Confirm & share works (button flips to Ask teammates)", True)
    page.click('[data-action="ask-teammates"]')
    page.wait_for_function("document.getElementById('checksPanel').innerText.includes('slides')", timeout=15000)
    ok("Ask teammates opens a check shown in the panel", True)
    for _ in range(2):
        page.locator("#checksPanel .note-item", has_text="slides").get_by_role("button", name="Simulate yes (sandbox)").click()
        page.wait_for_timeout(800)
    ok("simulated votes confirm the claim", "confirmed" in page.locator("#checksPanel").inner_text())
    chat("Can I get a 100 hour extension?", None)
    accept = page.locator(".quick-reply-btn.accept", has_text="Accept").last
    ok("COUNTER shows an Accept button: " + accept.inner_text(), accept.count() > 0)
    accept.click()
    page.wait_for_function("document.querySelectorAll('.decision-pill.grant').length > 0", timeout=90000)
    ok("Accept sends 'I accept' and the reply shows GRANT", "I accept" in page.locator(".msg.user").last.inner_text())
    print("console/page errors:", errors or "none")
print(f"{sum(results)}/{len(results)} passed")
