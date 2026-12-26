// Behavioral tests for the plain-JS composer; no browser/build dependencies.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function component({ realSocket = false } = {}) {
    const connections = [];
    const reconnects = [];
    const context = vm.createContext({
        window: { dispatchEvent() {}, location: { protocol: 'https:', host: 'example.com' } },
        CustomEvent: class { constructor(type, options) { Object.assign(this, { type, ...options }); } },
        console: { error() {}, warn() {} },
        setTimeout(callback) { reconnects.push(callback); },
        WebSocket: class {
            static CONNECTING = 0;
            static OPEN = 1;
            readyState = 0;
            frames = [];
            constructor() { connections.push(this); }
            open() { this.readyState = 1; this.onopen(); }
            send(frame) { this.frames.push(JSON.parse(frame)); }
            drop() { this.readyState = 3; this.onclose({ code: 1006 }); }
        },
    });
    const root = path.resolve(__dirname, '../../janito/web/frontend/js');
    for (const name of ['websocket', 'chatStore', 'chatEvents', 'chatMessages', 'chatScroll', 'chatHistory', 'chat']) {
        vm.runInContext(fs.readFileSync(path.join(root, name + '.js'), 'utf8'), context);
    }
    const comp = context.chatComponent();
    Object.assign(comp, {
        _autoResize() {}, _forceScrollToBottom() {}, _scrollToBottom() {},
        _handleSlashCommand() { return false; },
    });
    comp.sessionId = 'active';
    const store = comp._store('active');
    store.titled = true;
    comp.messages = store.messages;
    if (realSocket) {
        comp._createSocket(store.id);
        return { comp, store, connections, reconnects };
    }
    const sent = [];
    comp._socket = () => ({
        sendPrompt(content, mode) { sent.push({ content, mode }); return true; },
        sendCancel() { sent.push({ cancel: true }); return true; },
    });
    return { comp, store, sent };
}

for (const phase of ['connecting', 'streaming', 'between turns']) {
    test(`disconnect while ${phase} clears both queues and permits a fresh turn`, () => {
        const { comp, store, connections, reconnects } = component({ realSocket: true });
        const reloads = [];
        comp._loadHistory = id => reloads.push(id);
        const socket = connections[0];
        if (phase !== 'connecting') socket.open();
        comp.input = 'original';
        comp.sendPrompt();
        comp.input = 'later';
        comp.sendPrompt('queue');
        if (phase === 'streaming') comp._handleEvent({ type: 'token', content: 'partial' }, store);
        if (phase === 'between turns') comp._handleEvent({ type: 'done' }, store);
        comp.input = 'unfinished draft';
        socket.drop();
        assert.equal(store.messages.length, phase === 'between turns' ? 2 : 0);
        assert.equal(store.current, null);
        assert.equal(comp._current, null);
        assert.equal(comp.status, 'idle');
        assert.equal(store.pendingPrompts.length, 0);
        assert.equal(comp.input, 'unfinished draft');
        assert.ok(store.error);
        reconnects.shift()();
        connections[1].open();
        assert.deepEqual(reloads, [store.id]);
        assert.deepEqual(connections[1].frames, []);
        comp.sendPrompt();
        assert.equal(connections[1].frames[0].mode, 'send');
        comp._handleEvent({ type: 'done' }, store);
        assert.equal(store.status, 'idle');
    });
}

test('the composer shows Send when idle and Steer plus Queue in every busy state', () => {
    const template = fs.readFileSync(path.resolve(
        __dirname, '../../janito/web/backend/templates/partials/input_area.html'
    ), 'utf8');
    const buttons = [...template.matchAll(/<button\b([^>]*)>([\s\S]*?)<\/button>/g)];
    const primary = buttons.find(([, attrs]) => attrs.includes('data-composer-action="steer"'));
    const queue = buttons.find(([, attrs]) => attrs.includes('data-composer-action="queue"'));
    const queueCondition = queue[1].match(/\bx-show="([^"]+)"/)[1];
    const primaryLabel = primary[2].match(/\bx-text="([^"]+)"/)[1];
    const { comp, store } = component();
    for (const status of ['idle', 'waiting', 'streaming', 'tool_running']) {
        comp._setStatus(store, status);
        comp.status = status;
        const context = vm.createContext({ status: comp.status, steeringEnabled: true });
        const busy = status !== 'idle';
        assert.equal(vm.runInContext(queueCondition, context), busy);
        assert.equal(vm.runInContext(primaryLabel, context), busy ? 'Steer' : 'Send');
    }
    // Steering disabled: the primary busy action becomes Queue and the
    // separate Queue button is hidden in every state.
    for (const status of ['idle', 'waiting', 'streaming', 'tool_running']) {
        const context = vm.createContext({ status, steeringEnabled: false });
        assert.equal(vm.runInContext(queueCondition, context), false);
        assert.equal(vm.runInContext(primaryLabel, context), status === 'idle' ? 'Send' : 'Queue');
    }
});

test('Enter steers; Ctrl/Cmd+Enter queues; multiline and composition do not submit', () => {
    const { comp } = component();
    const sent = [];
    comp.sendPrompt = mode => sent.push(mode);
    for (const [options, expected] of [
        [{}, 'steer'], [{ ctrlKey: true }, 'queue'], [{ metaKey: true }, 'queue'],
        [{ shiftKey: true }, null], [{ ctrlKey: true, shiftKey: true }, null],
        [{ altKey: true }, null], [{ isComposing: true }, null],
        [{ keyCode: 229 }, null], [{ repeat: true }, null],
    ]) {
        let prevented = false;
        const before = sent.length;
        comp.onKeydown({ key: 'Enter', preventDefault() { prevented = true; }, ...options });
        assert.equal(prevented, expected !== null);
        assert.equal(sent.length - before, expected === null ? 0 : 1);
        if (expected) assert.equal(sent.at(-1), expected);
    }
});

for (const state of ['waiting', 'streaming', 'tool_running']) {
    for (const mode of ['steer', 'queue']) {
        test(`${mode} while ${state} preserves the active response and shows the pending message`, () => {
            const { comp, store, sent } = component();
            comp.input = 'original';
            comp.sendPrompt();
            const current = store.current;
            comp._setStatus(store, state);
            comp.status = state;
            comp.input = '  follow-up  ';
            comp.sendPrompt(mode);
            assert.equal(sent.at(-1).mode, mode);
            assert.equal(sent.at(-1).content, 'follow-up');
            assert.equal(comp.input, '');
            assert.equal(store.current, current);
            assert.equal(store.messages.length, 2);
            assert.equal(comp.pendingMessages()[0].mode, mode);
            assert.equal(store.status, state);
        });
    }
}

test('idle Enter and Ctrl+Enter both start a normal turn', () => {
    for (const mode of ['steer', 'queue']) {
        const { comp, store, sent } = component();
        comp.input = 'hello';
        comp.sendPrompt(mode);
        assert.equal(sent[0].mode, 'send');
        assert.equal(store.current.streaming, true);
        assert.equal(store.status, 'waiting');
        assert.equal(store.turnStartIndex, 0);
    }
});

test('failed sends keep the draft and do not enqueue or change history', () => {
    for (const state of ['idle', 'streaming']) {
        const { comp, store } = component();
        comp._socket = () => ({ sendPrompt() { return false; } });
        comp._setStatus(store, state);
        comp.status = state;
        comp.input = 'keep me';
        comp.sendPrompt('queue');
        assert.equal(comp.input, 'keep me');
        assert.equal(store.pendingPrompts.length, 0);
        assert.equal(store.messages.length, 0);
        assert.equal(store.status, state);
        assert.ok(store.error);
    }
});

test('steering splits the transcript at the safe boundary and cancellation rolls back the whole turn once', () => {
    const { comp, store } = component();
    comp._beginPrompt(store, 'earlier');
    comp._handleEvent({ type: 'done' }, store);
    const historySize = store.messages.length;
    comp.input = 'original';
    comp.sendPrompt();
    comp._handleEvent({ type: 'token', content: 'in progress' }, store);
    comp.input = 'change direction';
    comp.sendPrompt('steer');
    comp._handleEvent({ type: 'prompt_started', mode: 'steer', content: 'change direction' }, store);
    assert.equal(store.pendingPrompts.length, 0);
    assert.equal(store.messages.length, historySize + 4);
    assert.equal(store.turnStartIndex, historySize);
    comp.cancelRequest();
    assert.notEqual(store.status, 'idle');
    comp._handleEvent({ type: 'cancelled' }, store);
    comp._handleEvent({ type: 'cancelled' }, store);
    assert.equal(store.messages.length, historySize);
    assert.equal(store.current, null);
    assert.equal(store.status, 'idle');
});

test('queued turns start after done and background sessions never replace the active projection', () => {
    const { comp, store } = component();
    comp.input = 'original';
    comp.sendPrompt();
    comp.input = 'later';
    comp.sendPrompt('queue');
    comp._handleEvent({ type: 'done' }, store);
    assert.equal(store.status, 'waiting');
    assert.equal(store.pendingPrompts.length, 1);
    const background = comp._store('background');
    background.pendingPrompts.push({ content: 'background follow-up', mode: 'queue' });
    const activeMessages = comp.messages;
    comp._handleEvent({ type: 'prompt_started', mode: 'queue', content: 'background follow-up' }, background);
    assert.equal(comp.messages, activeMessages);
    assert.equal(comp.status, 'waiting');
    assert.equal(background.status, 'waiting');
    assert.equal(background.pendingPrompts.length, 0);
    comp._handleEvent({ type: 'prompt_started', mode: 'queue', content: 'later' }, store);
    assert.equal(store.pendingPrompts.length, 0);
    assert.equal(store.messages.at(-2).content, 'later');
    assert.equal(store.status, 'waiting');
});

test('stop acknowledged between turns leaves a completed response intact and the composer idle', () => {
    const { comp, store } = component();
    comp.input = 'original';
    comp.sendPrompt();
    comp.input = 'queued';
    comp.sendPrompt('queue');
    comp._handleEvent({ type: 'done' }, store);
    comp._handleEvent({ type: 'cancelled' }, store);
    assert.equal(store.messages.length, 2);
    assert.equal(store.pendingPrompts.length, 0);
    assert.equal(comp.status, 'idle');
});

test('a submission between queued turns cannot jump ahead of the pending history', () => {
    const { comp, store, sent } = component();
    comp.input = 'original';
    comp.sendPrompt();
    comp.input = 'queued first';
    comp.sendPrompt('queue');
    comp._handleEvent({ type: 'done' }, store);
    const historySize = store.messages.length;
    comp.input = 'queued second';
    comp.sendPrompt('queue');
    assert.equal(store.messages.length, historySize);
    assert.equal(sent.at(-1).mode, 'queue');
    assert.equal(store.pendingPrompts.length, 2);
});

test('steering before any output does not leave empty assistant bubbles', () => {
    const { comp, store } = component();
    comp._beginPrompt(store, 'original');
    comp._handleEvent({ type: 'prompt_started', mode: 'steer', content: 'one' }, store);
    comp._handleEvent({ type: 'prompt_started', mode: 'steer', content: 'two' }, store);
    assert.equal(store.messages.length, 4);
    assert.equal(store.messages.filter(m => m.role === 'assistant').length, 1);
});

test('session_start projects the steering flag and disabled steering queues busy Enter', () => {
    const { comp, store, sent } = component();
    comp.input = 'original';
    comp.sendPrompt();
    comp._setStatus(store, 'streaming');
    comp.status = 'streaming';
    comp._handleEvent({ type: 'session_start', steering_enabled: false }, store);
    assert.equal(comp.steeringEnabled, false);
    assert.equal(store.steeringEnabled, false);
    comp.input = 'follow-up';
    comp.sendPrompt(); // Enter defaults to 'steer' but must be routed to queue
    assert.equal(sent.at(-1).mode, 'queue');
    assert.equal(comp.pendingMessages()[0].mode, 'queue');
    // Idle sends are unaffected by the flag.
    comp._handleEvent({ type: 'done' }, store);
    comp._setStatus(store, 'idle');
    comp.status = 'idle';
    comp.input = 'next turn';
    comp.sendPrompt();
    assert.equal(sent.at(-1).mode, 'send');
});

test('the steering flag defaults to enabled and follows the active session on tab switch', () => {
    const { comp, store } = component();
    // Avoid real sockets/history fetches during tab switches.
    comp._createSocket = () => {};
    comp._loadHistory = async () => {};
    assert.equal(comp.steeringEnabled, true);
    comp._handleEvent({ type: 'session_start' }, store); // older server: no flag
    assert.equal(store.steeringEnabled, true);
    comp._handleEvent({ type: 'session_start', steering_enabled: false }, store);
    comp._store('background');
    comp.openSession('background');
    assert.equal(comp.steeringEnabled, true);
    comp.openSession('active');
    assert.equal(comp.steeringEnabled, false);
});

test('reasoning_summary event adds a distinct card and click reveals the original CoT', () => {
    const { comp, store } = component();
    comp.input = 'hello';
    comp.sendPrompt();
    comp._handleEvent({ type: 'reasoning', content: 'abcdef' }, store);
    comp._handleEvent({
        type: 'reasoning_summary',
        text: 'first summary',
        offset: 0,
        end_offset: 3,
        index: 1,
    }, store);
    const msg = store.current;
    const reasoning = msg.parts.find(part => part.kind === 'reasoning');
    const summary = msg.parts.find(part => part.kind === 'summary');
    assert.equal(reasoning.text, 'abcdef');
    assert.equal(summary.text, 'first summary');
    assert.equal(summary.offset, 0);
    assert.equal(summary.endOffset, 3);

    // Consecutive updates refresh the same summary card.
    comp._handleEvent({
        type: 'reasoning_summary',
        text: 'second summary',
        offset: 2,
        end_offset: 6,
        index: 2,
    }, store);
    const summaries = msg.parts.filter(part => part.kind === 'summary');
    assert.equal(summaries.length, 1);
    assert.equal(summaries[0].text, 'second summary');
    assert.equal(summaries[0].offset, 2);

    reasoning.open = false;
    comp.revealReasoning(msg, summaries[0]);
    assert.equal(reasoning.open, true);
    assert.equal(msg.activeSummaryOffset, 2);
});

test('history reconstruction loads persisted summaries and tolerates old sessions', () => {
    const { comp } = component();
    const oldUi = comp._historyToUi([
        { role: 'user', content: 'q' },
        { role: 'assistant', content: 'a', reasoning_content: 'old thinking' },
    ]);
    const oldAssistant = oldUi.find(msg => msg.role === 'assistant');
    assert.ok(oldAssistant.parts.some(part => part.kind === 'reasoning' && part.text === 'old thinking'));
    assert.equal(oldAssistant.parts.some(part => part.kind === 'summary'), false);

    const newUi = comp._historyToUi([
        { role: 'user', content: 'q' },
        {
            role: 'assistant',
            content: 'a',
            reasoning_content: 'new thinking',
            reasoning_summary: [{ text: 'short', offset: 0, end_offset: 4, index: 1 }],
        },
    ]);
    const assistant = newUi.find(msg => msg.role === 'assistant');
    const reasoning = assistant.parts.find(part => part.kind === 'reasoning');
    const summary = assistant.parts.find(part => part.kind === 'summary');
    assert.equal(reasoning.text, 'new thinking');
    assert.equal(summary.text, 'short');
    assert.equal(summary.offset, 0);
});
