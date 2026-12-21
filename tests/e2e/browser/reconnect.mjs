// Drive the served Alpine UI in Chromium, using the real WebSocket connection.
import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';

const browser = await chromium.launch({ executablePath: process.env.JANITO_E2E_BROWSER });
try {
    const page = await browser.newPage();
    page.setDefaultTimeout(15000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const prompts = [];
    page.on('websocket', socket => {
        if (!socket.url().includes('/api/chat/ws/')) return;
        socket.on('framesent', ({ payload }) => {
            const frame = JSON.parse(payload);
            if (frame.type === 'prompt') prompts.push([frame.mode, frame.content]);
        });
    });
    await page.goto(process.argv[2]);
    await page.getByLabel('Access token').fill(process.env.JANITO_WEB_TOKEN);
    await page.getByRole('button', { name: 'Sign in' }).click();

    const connected = page.locator('.status-bar .conn-dot.connected');
    const input = page.getByRole('textbox', { name: 'Message', exact: true });
    const queue = page.locator('[data-composer-action="queue"]');
    const pending = page.locator('.composer-pending-item');
    const send = async (text, key = 'Enter') => {
        await input.fill(text);
        await input.press(key);
    };
    await connected.waitFor();
    await send('first');
    await page.locator('.assistant strong').filter({ hasText: /^saved$/ }).waitFor();
    await queue.waitFor({ state: 'hidden' });

    // AskUser keeps the turn open until the connection is dropped.
    await send('interrupt');
    await page.locator('.prompt-card-question').waitFor();
    await send('queued', 'Control+Enter');
    await send('steering');
    await pending.nth(1).waitFor();
    await input.fill('draft');

    // Close only the underlying transport. The app's normal close handler,
    // automatic reconnect, and history fetch all run without a page reload.
    const restored = page.waitForResponse(response =>
        /\/api\/chat\/sessions\/[^/]+$/.test(response.url()) && response.request().method() === 'GET'
    );
    await page.evaluate(() => {
        const [socket] = window.__janitoSessionSockets.values();
        socket.ws.close();
    });
    const history = await (await restored).json();
    assert.deepEqual(history.messages.filter(m => m.role === 'user').map(m => m.content), ['first']);
    await connected.waitFor();
    await pending.first().waitFor({ state: 'hidden' });
    await queue.waitFor({ state: 'hidden' });
    assert.equal(await input.inputValue(), 'draft');
    assert.equal(await page.locator('.message.user').count(), 1);
    await send('retry');
    await page.locator('.message.assistant').filter({ hasText: 'recovered' }).waitFor();
    await queue.waitFor({ state: 'hidden' });
    assert.equal(await page.locator('.message.user').count(), 2);
    assert.deepEqual(prompts, [
        ['send', 'first'], ['send', 'interrupt'], ['queue', 'queued'],
        ['steer', 'steering'], ['send', 'retry'],
    ]);
    assert.deepEqual(errors, []);
} finally {
    await browser.close();
}
