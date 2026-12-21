// Drive the served Alpine UI in Chromium, using the real WebSocket connection.
import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';

export async function runChat(scenario) {
    const browser = await chromium.launch({ executablePath: process.env.JANITO_E2E_BROWSER });
    try {
        const page = await browser.newPage();
        page.setDefaultTimeout(15000);
        const errors = [];
        page.on('pageerror', error => errors.push(error.message));
        const prompts = [];
        const events = [];
        page.on('websocket', socket => {
            if (!socket.url().includes('/api/chat/ws/')) return;
            socket.on('framesent', ({ payload }) => {
                const frame = JSON.parse(payload);
                if (frame.type === 'prompt') prompts.push([frame.mode, frame.content]);
            });
            socket.on('framereceived', ({ payload }) => events.push(JSON.parse(payload)));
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
        await scenario({ page, connected, input, queue, pending, send, prompts, events });
        assert.deepEqual(errors, []);
    } finally {
        await browser.close();
    }
}
