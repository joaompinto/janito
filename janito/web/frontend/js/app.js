// Root Alpine.js component — layout + drawers only.
//
// Session/chat orchestration is intentionally NOT done here via x-ref.
// In Alpine 3 an x-ref placed on the same element as a nested x-data is
// registered on that nested component, not the parent — so the parent cannot
// reach child component data through $refs. Instead, components communicate
// through window CustomEvents (see sessions.js and chat.js):
//
//   sessions.js  -> 'janito-open-session'   (chat.js listens, connects WS)
//   chat.js      -> 'janito-sessions-refresh' (sessions.js listens, reloads)
//   chat.js      -> 'janito-session-title'  (sessions.js listens, patches label)
//   chat.js      -> 'janito-connection', 'janito-usage' (statusBar listens)
//
// $root is NOT used for cross-component access. In Alpine 3 $root resolves to
// the INNERMOST x-data scope (not the outermost/root one), so $root.toggleTheme
// inside a nested child component would fail. Instead, expressions reference
// this component's methods/props bare (e.g. @click="toggleTheme()"); Alpine's
// scope merging walks up the DOM to find them on the parent x-data.
//
// Theme
// -----
// base.html applies the saved override or browser preference before first
// paint. Keep the topbar switcher in sync with the displayed theme.

function appComponent() {
    const narrowScreen = window.matchMedia('(max-width: 767px)');
    return {
        mobile: narrowScreen.matches,
        desktopSidebarOpen: true,
        mobileSidebarOpen: false,
        get sidebarOpen() {
            return this.mobile ? this.mobileSidebarOpen : this.desktopSidebarOpen;
        },
        settingsOpen: false,
        mcpOpen: false,
        theme: 'light',          // 'light' | 'dark' — synced to <html data-theme>
        toast: null,             // { kind: 'ok'|'error', text } while shown
        _toastTimer: null,

        init() {
            const syncTheme = () => this.setTheme(resolveTheme());
            syncTheme();
            darkThemePreference.addEventListener('change', syncTheme);

            narrowScreen.addEventListener('change', ({ matches }) => {
                this.mobile = matches;
                this.closeMobileSidebar();
            });
            window.addEventListener('janito-open-session', () => this.closeMobileSidebar());

            // Transient notifications broadcast by nested components
            // (e.g. the provider switcher).  The toast element lives at the
            // root of this component (bottom of index.html).
            window.addEventListener('janito-toast', (e) => this.showToast(e.detail));
        },

        showToast(detail) {
            const kind = (detail && detail.kind) || 'ok';
            const text = (detail && detail.text) || '';
            if (this._toastTimer) clearTimeout(this._toastTimer);
            this.toast = { kind, text };
            this._toastTimer = setTimeout(() => {
                this.toast = null;
                this._toastTimer = null;
            }, 3000);
        },

        setTheme(theme) {
            this.theme = theme;
            document.documentElement.dataset.theme = theme;
        },

        toggleTheme() {
            themeOverride = this.theme === 'dark' ? 'light' : 'dark';
            this.setTheme(themeOverride);
            try {
                localStorage.setItem('janito-theme', themeOverride);
            } catch (e) { /* storage unavailable — theme just won't persist */ }
        },

        toggleSettings() {
            this.settingsOpen = !this.settingsOpen;
            if (this.mcpOpen) this.mcpOpen = false;
        },

        toggleMcp() {
            this.mcpOpen = !this.mcpOpen;
            if (this.settingsOpen) this.settingsOpen = false;
        },

        closeDrawers() {
            this.settingsOpen = false;
            this.mcpOpen = false;
        },

        toggleSidebar() {
            if (!this.mobile) {
                this.desktopSidebarOpen = !this.desktopSidebarOpen;
                return;
            }
            this.mobileSidebarOpen = true;
            this.$nextTick(() => document.getElementById('sidebar-close').focus());
        },

        closeMobileSidebar() {
            if (!this.mobileSidebarOpen) return;
            this.mobileSidebarOpen = false;
            this.$nextTick(() => document.getElementById('sidebar-toggle').focus());
        },
    };
}
