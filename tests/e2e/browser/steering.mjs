import assert from 'node:assert/strict';
import { runChat } from './chat.mjs';

await runChat(async ({ page, input, queue, pending, send, events }) => {
    await send('original');
    const answer = page.locator('.prompt-card-input');
    await answer.waitFor();
    // Submit both follow-ups first so a single FIFO for all three messages
    // would put the steering instruction in the wrong turn.
    await input.fill('first followup');
    await queue.click();
    await send('second followup', 'Control+Enter');
    await input.fill('adjust');
    await page.locator('[data-composer-action="steer"]').click();
    await pending.nth(2).waitFor();
    assert.equal(await page.locator('.message.user').count(), 1);

    // Answering AskUser on the same socket releases the tool only after
    // the server has read both queued prompts and the steering instruction.
    await answer.fill('proceed');
    await answer.press('Enter');
    await page.locator('.message.assistant').filter({ hasText: 'second answer' }).waitFor();
    await queue.waitFor({ state: 'hidden' });
    assert.equal(await pending.count(), 0);
    assert.deepEqual(await page.locator('.message.user .pre-wrap').allTextContents(), [
        'original', 'adjust', 'first followup', 'second followup',
    ]);
    const boundaries = events
        .filter(e => ['tool_result', 'prompt_started', 'done'].includes(e.type))
        .map(e => e.type === 'prompt_started' ? [e.mode, e.content] : e.type);
    assert.deepEqual(boundaries, [
        'tool_result', ['steer', 'adjust'], 'done',
        ['queue', 'first followup'], 'done', ['queue', 'second followup'], 'done',
    ]);
});
