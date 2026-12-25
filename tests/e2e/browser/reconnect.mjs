import assert from 'node:assert/strict';
import { runChat } from './chat.mjs';

await runChat(async ({ page, connected, input, queue, pending, send, prompts }) => {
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
});
