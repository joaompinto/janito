// UI message builders (ordered reasoning / text / tool cards).
// Folded into the Alpine component via Object.assign in chat.js.

window.ChatMessagesMixin = {
    // Append streamed/history text. Consecutive text merges into the last
    // text part; `joiner` separates history turns ('\n\n'), streaming uses ''.
    _appendTextPart(m, text, joiner = '') {
        const last = m.parts[m.parts.length - 1];
        if (last && last.kind === 'text') {
            last.text += joiner + text;
        } else {
            m.parts.push({ kind: 'text', text });
        }
        m.rawContent = (m.rawContent ? m.rawContent + joiner : '') + text;
        m.content = m.rawContent;
    },

    // Append reasoning. `open=true` so cards start expanded both for live
    // streaming and for history loaded from a session (loaded cards are
    // auto-expanded too). Reasoning that arrives right after reasoning
    // continues the same card; any other part kind in between starts a NEW
    // reasoning card -> multiple interleaved cards.
    _appendReasoningPart(m, text, open) {
        const last = m.parts[m.parts.length - 1];
        if (last && last.kind === 'reasoning') {
            last.text += text;
        } else {
            m.parts.push({ kind: 'reasoning', text, open });
        }
    },

    // Append/update a live reasoning summary card. Consecutive updates merge
    // into the same card (latest summary wins) so the web UI shows one
    // updating box; the full update history is persisted separately.
    _appendSummaryPart(m, update) {
        const text = (update && update.text) || '';
        if (!text) return;
        const last = m.parts[m.parts.length - 1];
        if (last && last.kind === 'summary') {
            last.text = text;
            last.offset = update.offset || 0;
            last.endOffset = update.end_offset != null ? update.end_offset : last.offset;
            last.index = update.index || 0;
        } else {
            m.parts.push({
                kind: 'summary',
                text,
                offset: update.offset || 0,
                endOffset: update.end_offset != null ? update.end_offset : (update.offset || 0),
                index: update.index || 0,
                open: true,
            });
        }
    },

    // Clicking a summary card opens the matching original reasoning card
    // (best-effort positioning by character offset) so the CoT stays intact
    // and one click away.
    revealReasoning(msg, summaryPart) {
        const target = summaryPart && summaryPart.offset ? summaryPart.offset : 0;
        let cursor = 0;
        let match = null;
        for (const part of msg.parts || []) {
            if (part.kind !== 'reasoning') continue;
            const end = cursor + (part.text || '').length;
            if (target >= cursor && target <= end) {
                match = part;
                break;
            }
            cursor = end;
        }
        if (!match) match = (msg.parts || []).find(part => part.kind === 'reasoning');
        if (match) {
            match.open = true;
            msg.activeSummaryOffset = target;
        }
    },

    _newMessage(role, content = '') {
        const msg = {
            role,
            content: content,
            rawContent: content,
            parts: [],           // ordered: {kind:'reasoning'|'text'|'tool', ...}
            toolCalls: [],       // flat list (for id lookup on tool_* events)
            usage: null,
            streaming: false,
            done: role === 'user',
        };
        // Assistant text parts are added via _appendTextPart as they stream.
        // (User messages render through a dedicated block, not `parts`, so
        //  we never seed a part for them here to avoid double-rendering.)
        return msg;
    },

    _findToolCall(msg, id) {
        return msg.toolCalls.find(tc => tc.id === id);
    },
};
