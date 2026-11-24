#!/usr/bin/env node
/*
 * Drive the running ZCode desktop app through its Chrome DevTools endpoint.
 * The Python adapter supplies the prompt file and result path; this script
 * starts a fresh task, sends the prompt, and waits for the turn to finish.
 */
const fs = require("fs");
const { chromium } = require("playwright-core");

function arg(name, fallback) {
  const index = process.argv.indexOf(name);
  return index >= 0 && process.argv[index + 1] ? process.argv[index + 1] : fallback;
}

async function main() {
  const cdpUrl = arg("--cdp", "http://127.0.0.1:9222");
  const promptFile = arg("--prompt-file");
  const resultFile = arg("--result-file");
  const timeoutSeconds = Number(arg("--timeout", "1800"));
  const modelName = arg("--model", "GLM-5.3-Flash");
  const effort = String(arg("--effort", "max")).toLowerCase();
  if (!promptFile || !resultFile) throw new Error("missing --prompt-file or --result-file");
  const prompt = fs.readFileSync(promptFile, "utf8");

  const browser = await chromium.connectOverCDP(cdpUrl);
  const context = browser.contexts()[0];
  const page = context.pages().find((p) => p.url().includes("renderer/index.html")) || context.pages()[0];
  if (!page) throw new Error("ZCode renderer page not found");

  const result = { ok: false, started: false, timed_out: false, text: "", error: null, permission: null };
  try {
    await page.keyboard.press("Escape").catch(() => {});
    const newTask = page.getByRole("button", { name: "新建任务" });
    if (await newTask.count()) {
      await newTask.first().click().catch(() => {});
      await page.waitForTimeout(700);
    }

    const modelButton = page.locator("button").filter({ hasText: /GLM-/ }).first();
    const openModelMenu = async () => {
      if (!(await modelButton.count())) return;
      await modelButton.first().click().catch(() => {});
      await page.waitForTimeout(350);
    };
    if (await modelButton.count()) {
      const currentModel = (await modelButton.innerText().catch(() => "")).trim();
      if (modelName && !currentModel.includes(modelName)) {
        await openModelMenu();
        const option = page.getByText(modelName, { exact: true });
        if (await option.count()) {
          await option.first().click().catch(() => {});
          await page.waitForTimeout(350);
        }
      }

      // The composer effort is a slider inside the model menu (100 = highest).
      if (effort && effort !== "default") {
        if (!(await page.locator(".composer-thought-slider").count())) {
          await openModelMenu();
        }
        const slider = page.locator(".composer-thought-slider").first();
        if (await slider.count()) {
          const ratio = { low: 0.08, medium: 0.45, high: 0.78, max: 0.98, highest: 0.98 }[effort] ?? 0.98;
          const box = await slider.boundingBox();
          if (box) {
            await slider.click({ position: { x: Math.max(2, Math.min(box.width - 2, box.width * ratio)), y: box.height / 2 } }).catch(() => {});
            await page.waitForTimeout(250);
          }
        }
      }
      await page.keyboard.press("Escape").catch(() => {});
      await page.waitForTimeout(200);
    }

    // ZCode defaults to "变更前确认" and will block on a permission dialog for
    // every file edit. Switch the task to "完全访问" before sending.
    const permissionButton = page
      .locator("button")
      .filter({ hasText: /^(变更前确认|自主模式|完全访问|计划模式)$/ })
      .first();
    try {
      await permissionButton.waitFor({ state: "visible", timeout: 5000 });
      let currentPermission = (await permissionButton.innerText().catch(() => "")).trim();
      result.permission = currentPermission;
      if (!currentPermission.includes("完全访问")) {
        await permissionButton.click().catch(() => {});
        await page.waitForTimeout(700);
        const fullAccess = page.getByText("完全访问", { exact: true }).first();
        try {
          await fullAccess.waitFor({ state: "visible", timeout: 4000 });
          await fullAccess.click();
          await page.waitForTimeout(700);
          const confirm = page.getByRole("button", { name: "确认启用" }).first();
          await confirm.waitFor({ state: "visible", timeout: 4000 });
          const riskCheckbox = page.locator('[role="checkbox"]').first();
          if (await riskCheckbox.count()) {
            await riskCheckbox.click().catch(() => {});
            await page.waitForTimeout(250);
          }
          if (!(await confirm.isDisabled().catch(() => true))) {
            await confirm.click().catch(() => {});
            await page.waitForTimeout(800);
          }
        } catch {
          // The menu/dialog may not appear if the mode was already switched.
        }
        currentPermission = (await permissionButton.innerText().catch(() => "")).trim();
        result.permission = currentPermission;
      }
    } catch {
      result.permission = "unavailable";
    }

    const composer = page.locator('[contenteditable="true"]').first();
    await composer.waitFor({ state: "visible", timeout: 15000 });
    await composer.click();
    await composer.fill(prompt);
    await page.waitForTimeout(250);

    const send = page.getByRole("button", { name: "发送" }).first();
    await send.waitFor({ state: "visible", timeout: 10000 });
    await send.click();
    result.started = true;

    const startDeadline = Date.now() + 30000;
    while (Date.now() < startDeadline) {
      const body = await page.locator("body").innerText();
      if (/停止生成|工作中|正在执行/.test(body)) break;
      await page.waitForTimeout(500);
    }

    const deadline = Date.now() + timeoutSeconds * 1000;
    let last = "";
    while (Date.now() < deadline) {
      last = await page.locator("body").innerText();
      const running = /停止生成|工作中|正在执行/.test(last);
      const sendVisible = (await page.getByRole("button", { name: "发送" }).count()) > 0;
      if (!running && sendVisible) break;
      await page.waitForTimeout(1000);
    }
    result.text = last.slice(-6000);
    result.timed_out = Date.now() >= deadline;
    const serviceError = /当前系统繁忙|体验套餐可用额度已用完|请切换到 Coding Plan 订阅或等待额度恢复/.test(last);
    if (serviceError) {
      result.error = "ZCode model service unavailable (quota/busy)";
      result.ok = false;
    } else {
      result.ok = !result.timed_out;
    }
  } catch (error) {
    result.error = String(error && error.stack ? error.stack : error);
  } finally {
    fs.writeFileSync(resultFile, JSON.stringify(result, null, 2) + "\n", "utf8");
  }
  process.exit(result.ok ? 0 : result.timed_out ? 3 : 1);
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
