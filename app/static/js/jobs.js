const OmniJobs = (() => {
    const languageName = code => new Intl.DisplayNames([i18n.currentLang], { type: 'language' }).of(code);

    function sentence({ code, ...vars }) {
        if (vars.reason) vars.reason = t(vars.reason in translations.en ? vars.reason : 'err_generic', vars.details || {});
        return t(code, vars.heard ? { ...vars, chosen: languageName(vars.chosen), heard: languageName(vars.heard) } : vars);
    }

    function notes(found = []) {
        const files = [...new Set(found.map(note => note.file || ''))];
        return files.map(file => {
            const text = found.filter(note => (note.file || '') === file).map(sentence).join(' ');
            return file && files.length > 1 ? `${file}: ${text}` : text;
        }).join('\n');
    }

    const unread = (found = []) => found.some(({ code }) => code === 'note_pages_no_text');

    const ACTIVE_POLL_MS = 1500;
    const BADGE_POLL_MS = 8000;
    const IDLE_POLL_MS = 30000;
    const OPEN_PAGES = { pdf: '/pdf', convert: '/', compress: '/compress', anki: '/anki', chat: '/chat' };
    const state = { jobs: [], retentionHours: 24, serverOffset: 0, loaded: false };
    const listeners = [];
    let timer = null;
    let inFlight = false;
    let mounted = false;
    let openMenu = null;

    const ICONS = {
        convert: '<path d="m17 2 4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="m7 22-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/>',
        compress: '<path d="m15 15 6 6"/><path d="m15 9 6-6"/><path d="M21 16v5h-5"/><path d="M21 8V3h-5"/><path d="M3 16v5h5"/><path d="m3 21 6-6"/><path d="M3 8V3h5"/><path d="M9 9 3 3"/>',
        pdf: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
        video: '<path d="m16 13 5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5"/><rect x="2" y="6" width="14" height="12" rx="2"/>',
        note: '<path d="M4 4h16v12l-4 4H4z"/><path d="M16 20v-4h4"/><path d="M8 9h8M8 13h5"/>',
        steps: '<path d="M5 4v16M5 7h9l3 3-3 3H5"/><circle cx="19" cy="18" r="2"/>',
        anki: '<rect x="3" y="7" width="14" height="14" rx="2"/><path d="M7 3h12a2 2 0 012 2v12"/>'
    };
    const ACTION_ICONS = {
        download: '<path d="M12 15V3"/><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/>',
        cancel: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
        edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
        reopen: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
        remove: '<path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>'
    };

    function svg(paths) {
        return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
    }

    function running() {
        return state.jobs.filter(job => job.status === 'running');
    }

    const alerts = {
        key: 'omniconv_alerts',
        supported: 'Notification' in window && window.isSecureContext,
        enabled() {
            try {
                return this.supported && Notification.permission === 'granted' && localStorage.getItem(this.key) === '1';
            } catch (e) {
                return false;
            }
        },
        async set(wanted) {
            const on = wanted && await Notification.requestPermission() === 'granted';
            try { localStorage.setItem(this.key, on ? '1' : '0'); } catch (e) {}
            return on;
        },
        async show(job) {
            const text = t(job.status === 'completed' ? 'notify_done' : 'notify_failed');
            const options = { body: job.title, tag: `job-${job.id}`, icon: '/static/apple-touch-icon.png' };
            const worker = await navigator.serviceWorker?.getRegistration();
            if (worker) worker.showNotification(text, options);
            else new Notification(text, options);
        }
    };

    function announce(before) {
        if (!document.hidden || !alerts.enabled()) return;
        state.jobs.filter(job => before.has(job.id) && ['completed', 'failed', 'interrupted'].includes(job.status)).forEach(job => alerts.show(job).catch(() => null));
    }

    async function load() {
        const res = await fetch('/api/jobs', { cache: 'no-store' });
        const body = await res.json();
        if (!body.success) throw new Error('jobs');
        state.jobs = body.data.jobs || [];
        state.retentionHours = body.data.retention_hours ?? 24;
        state.serverOffset = body.data.server_time * 1000 - Date.now();
        state.loaded = true;
    }

    function schedule() {
        clearTimeout(timer);
        timer = setTimeout(tick, !running().length ? IDLE_POLL_MS : mounted ? ACTIVE_POLL_MS : BADGE_POLL_MS);
    }

    async function tick() {
        if (inFlight) return;
        if (document.hidden && state.loaded && !(alerts.enabled() && running().length)) {
            schedule();
            return;
        }
        inFlight = true;
        try {
            const before = new Set(running().map(job => job.id));
            await load();
            announce(before);
            updateNavBadge();
            listeners.forEach(fn => fn(state));
        } catch (e) {
            console.debug('Jobs could not be refreshed', e);
        } finally {
            inFlight = false;
            schedule();
        }
    }

    function refresh() {
        clearTimeout(timer);
        return tick();
    }

    function subscribe(fn) {
        listeners.push(fn);
        if (state.loaded) fn(state);
    }

    function updateNavBadge() {
        const link = document.querySelector('a.nav-link[href="/jobs"]');
        if (!link) return;
        let badge = link.querySelector('.nav-badge');
        const count = running().length;
        if (!count) {
            badge?.remove();
            return;
        }
        if (!badge) {
            badge = document.createElement('span');
            badge.className = 'nav-badge';
            link.appendChild(badge);
        }
        badge.textContent = String(count);
        badge.title = t('jobs_running_count', { count });
    }

    async function remove(id) {
        const res = await fetch(`/api/jobs/${encodeURIComponent(id)}`, { method: 'DELETE' });
        const body = await res.json().catch(() => ({}));
        await refresh();
        return body;
    }

    function zipUrl(ids) {
        return `/api/jobs/zip?ids=${ids.map(encodeURIComponent).join(',')}`;
    }

    async function clear(everything) {
        const question = t(everything ? 'jobs_clear_all_confirm' : 'jobs_clear_confirm');
        if (!await OmniDialog.confirm(question, { action: 'dialog_clear', danger: true })) return;
        await OmniApi.request(everything ? '/api/jobs?running=1' : '/api/jobs', { method: 'DELETE' }).catch(error => Toast.error(error.message));
        await refresh();
    }

    function openUrl(target, jobId) {
        return `${OPEN_PAGES[target]}?job=${encodeURIComponent(jobId)}`;
    }

    function openLinks(job) {
        return (job.open_in || []).map(target => `<a href="${openUrl(target, job.id)}">${escapeHtml(t(`jobs_open_${target}`))}</a>`).join('');
    }

    async function showNextSteps(box, jobId) {
        box.classList.add('hidden');
        box.dataset.job = jobId;
        await load().catch(() => null);
        const job = state.jobs.find(({ id }) => id === jobId);
        if (job) OmniActions.finished(job);
        if (box.dataset.job !== jobId || !job?.open_in?.length) return;
        const links = OmniActions.after(job).map(action => `<a href="${escapeHtml(OmniActions.link(action, { job: jobId }))}" data-action="${action.id}" data-i18n="action_${action.id}">${escapeHtml(OmniActions.name(action))}</a>`).join('');
        box.innerHTML = `<span data-i18n="action_then">${escapeHtml(t('action_then'))}</span>${links || openLinks(job)}`;
        box.classList.remove('hidden');
    }

    async function takeHandoffs() {
        const query = new URLSearchParams(location.search);
        const jobId = query.get('job'), files = (query.get('file') || '').split(',').filter(Boolean);
        if (!jobId && !files.length) return [];
        query.delete('job');
        query.delete('file');
        history.replaceState(null, '', `${location.pathname}${query.size ? `?${query}` : ''}`);
        if (jobId) return [await OmniApi.post(`/api/jobs/${encodeURIComponent(jobId)}/open`)];
        return Promise.all(files.map(id => OmniApi.request(`/api/files/${encodeURIComponent(id)}`)));
    }

    const takeHandoff = async () => (await takeHandoffs())[0] || null;

    function relative(targetSeconds) {
        const diff = targetSeconds * 1000 - (Date.now() + state.serverOffset);
        const abs = Math.abs(diff);
        const rtf = new Intl.RelativeTimeFormat(i18n.currentLang, { numeric: 'auto' });
        if (abs < 3600000) return rtf.format(Math.round(diff / 60000), 'minute');
        if (abs < 86400000) return rtf.format(Math.round(diff / 3600000), 'hour');
        return rtf.format(Math.round(diff / 86400000), 'day');
    }

    function formatName(value) {
        const v = String(value || '').toLowerCase();
        if (v.startsWith('ocr-')) return `${v.slice(4).toUpperCase()} (OCR)`;
        if (v === 'pdf_ocr') return 'PDF (OCR)';
        if (v === 'images') return t('jobs_format_images');
        if (v === 'form') return t('nav_forms');
        if (v === 'pile') return t('nav_pile');
        return v.toUpperCase();
    }

    function describe(job) {
        if (job.kind === 'convert') return `${formatName(job.src)} → ${formatName(job.dst)}`;
        if (job.kind === 'compress') return `${formatName(job.src)} · ${t('activity_compression')}`;
        if (job.kind === 'pdf') return `PDF · ${t(`pdf_tool_${job.dst}`, job.dst)}`;
        if (job.kind === 'anki') return job.dst === 'cards' ? t('jobs_anki') : `${t('jobs_anki')} · ${formatName(job.dst)}`;
        if (job.kind === 'note') return `${t('jobs_kind_note')} · ${formatName(job.dst)}`;
        if (job.kind === 'steps') return OmniSteps.describe(job) || (job.dst === 'compress' ? `${formatName(job.src)} · ${t('activity_compression')}` : `${formatName(job.src)} → ${formatName(job.dst.replace('convert:', ''))}`);
        const playlist = job.dst.startsWith('playlist:');
        const label = playlist ? job.dst.slice(9) : job.dst;
        const quality = label === 'best' ? t('jobs_best_quality') : label === 'mp3' ? 'MP3' : label;
        return [job.src, playlist ? t('jobs_playlist') : null, quality].filter(Boolean).join(' · ');
    }

    function interruptedText(job) {
        const { done = 0, total = null, size = 0 } = job.kept || {};
        const reason = job.error_code && job.error_code !== 'err_job_interrupted' ? t(job.error_code) : null;
        const progress = total ? t('jobs_interrupted_at', { done, total }) : done ? t('jobs_interrupted_parts', { count: done }) : t('jobs_interrupted');
        return [progress, reason, size && t('jobs_takes', { size: formatBytes(size) }), job.expires_at && t('jobs_expires', { time: relative(job.expires_at) })].filter(Boolean).join(' · ');
    }

    function statusText(job) {
        if (job.status === 'running') {
            if (job.starts_at) return t('steps_starts', { time: OmniSteps.time(job.starts_at) });
            return job.progress > 0 ? `${Math.floor(job.progress)}%` : t('jobs_status_running');
        }
        if (job.status === 'completed') {
            if (job.dst === 'cards') return t(job.deck_id ? 'jobs_deck_ready' : 'jobs_deck_gone');
            const left = (job.reviews || []).reduce((sum, review) => sum + review.unsure, 0);
            if (left) return t('review_to_check', { count: left });
            if (job.reviews?.length && job.dst === 'pile') return t('pile_ready');
            if (job.reviews?.length && !job.file_available) return t('review_checked');
            if (!job.file_available) return t('jobs_file_missing');
            return [job.output_size && formatBytes(job.output_size), job.expires_at && t('jobs_expires', { time: relative(job.expires_at) })].filter(Boolean).join(' · ');
        }
        if (job.status === 'cancelled') return t('jobs_status_cancelled');
        if (job.status === 'interrupted') return interruptedText(job);
        const fallback = job.error || t('jobs_status_failed');
        return job.error_code && job.error_code.startsWith('err_') ? t(job.error_code, fallback) : fallback;
    }

    function iconLink(href, icon, key) {
        return `<a class="job-action" href="${href}" title="${escapeHtml(t(key))}" aria-label="${escapeHtml(t(key))}">${svg(ACTION_ICONS[icon])}</a>`;
    }

    function reviewLinks(reviews = []) {
        return reviews.map(review => {
            const text = reviews.length > 1 ? review.title : t(review.unsure ? 'review_open' : 'review_look');
            return `<a class="job-action primary job-resume" href="/review/${encodeURIComponent(review.id)}">${escapeHtml(text)}</a>`;
        });
    }

    function showReviews(box, reviews = []) {
        box.classList.toggle('hidden', !reviews.length);
        box.replaceChildren(...reviews.map(review => {
            const link = document.createElement('a');
            link.href = `/review/${encodeURIComponent(review.id)}`;
            const text = document.createElement('span');
            i18n.set(text, review.unsure ? 'review_to_check' : 'review_look', { count: review.unsure });
            link.append(...(reviews.length > 1 ? [`${review.title}: `] : []), text);
            return link;
        }));
    }

    function actions(job) {
        const out = reviewLinks(job.reviews);
        const links = openLinks(job);
        if (links) {
            out.push(`<details class="job-open" data-open-id="${escapeHtml(job.id)}" ${openMenu === job.id ? 'open' : ''}><summary class="job-action">${escapeHtml(t('jobs_open_in'))}</summary><div class="job-open-menu">${links}</div></details>`);
        }
        if (job.deck_id && job.status !== 'running') out.push(iconLink(`/anki?deck=${encodeURIComponent(job.deck_id)}`, 'edit', 'jobs_edit_deck'));
        if (job.source_files?.length) {
            out.push(iconLink(`/pdf?file=${job.source_files.map(encodeURIComponent).join(',')}&tool=${encodeURIComponent(job.dst)}`, 'reopen', 'jobs_reopen'));
        }
        if (job.url && job.status !== 'running') out.push(iconLink(`/youtube?url=${encodeURIComponent(job.url)}`, 'reopen', 'jobs_again'));
        if (job.status === 'completed' && job.file_available) {
            out.push(`<a class="job-action primary" href="/api/jobs/${encodeURIComponent(job.id)}/download" title="${escapeHtml(t('jobs_download'))}" aria-label="${escapeHtml(t('jobs_download'))}">${svg(ACTION_ICONS.download)}</a>`);
        }
        if (job.status === 'running') {
            out.push(`<button type="button" class="job-action" data-action="cancel" data-id="${escapeHtml(job.id)}" title="${escapeHtml(t('jobs_cancel'))}" aria-label="${escapeHtml(t('jobs_cancel'))}">${svg(ACTION_ICONS.cancel)}</button>`);
        }
        if (job.kept) out.push(`<button type="button" class="job-action primary job-resume" data-action="resume" data-id="${escapeHtml(job.id)}">${escapeHtml(t('jobs_resume'))}</button>`);
        if (job.status !== 'running') {
            out.push(`<button type="button" class="job-action" data-action="remove" data-id="${escapeHtml(job.id)}" title="${escapeHtml(t('jobs_remove'))}" aria-label="${escapeHtml(t('jobs_remove'))}">${svg(ACTION_ICONS.remove)}</button>`);
        }
        return out.join('');
    }

    function renderItem(job) {
        const progress = job.status === 'running'
            ? `<div class="progress-track job-progress"><div class="progress-bar"></div></div>`
            : '';
        return `
            <div class="job-row is-${escapeHtml(job.status)}">
                <div class="job-icon">${svg(ICONS[job.kind] || ICONS.convert)}</div>
                <div class="job-main">
                    <div class="job-title" title="${escapeHtml(job.title)}">${escapeHtml(job.title)}</div>
                    <div class="job-meta"><span>${escapeHtml(describe(job))}</span><span class="job-status"></span></div>
                    ${progress}
                </div>
                <div class="job-actions">${actions(job)}</div>
            </div>`;
    }

    function mount(root) {
        mounted = true;
        const list = root.querySelector('[data-jobs-list]');
        const empty = root.querySelector('[data-jobs-empty]');
        const note = root.querySelector('[data-jobs-note]');
        const clearButton = root.querySelector('[data-jobs-clear]');
        const clearAllButton = root.querySelector('[data-jobs-clear-all]');
        const zip = root.querySelector('[data-jobs-zip]');

        const rows = new Map();

        function ready() {
            return state.jobs.filter(job => job.status === 'completed' && job.file_available);
        }

        function rowFor(job) {
            const html = renderItem(job);
            let known = rows.get(job.id);
            if (known?.html !== html) {
                const template = document.createElement('template');
                template.innerHTML = html.trim();
                const row = template.content.firstElementChild;
                const focused = known?.row.contains(document.activeElement);
                known?.row.replaceWith(row);
                known = { html, row };
                rows.set(job.id, known);
                if (focused) row.querySelector('.job-action')?.focus();
            }
            known.row.querySelector('.job-status').textContent = statusText(job);
            const bar = known.row.querySelector('.progress-bar');
            if (bar) bar.style.width = `${Math.max(3, Math.min(100, job.progress || 0))}%`;
            return known.row;
        }

        function render() {
            const jobs = state.jobs;
            const wanted = jobs.map(rowFor);
            const kept = new Set(jobs.map(job => job.id));
            [...rows].filter(([id]) => !kept.has(id)).forEach(([id, { row }]) => {
                row.remove();
                rows.delete(id);
            });
            wanted.forEach((row, index) => {
                if (list.children[index] !== row) list.insertBefore(row, list.children[index] || null);
            });
            empty.classList.toggle('hidden', jobs.length > 0);
            clearButton.classList.toggle('hidden', !jobs.some(job => !['running', 'interrupted'].includes(job.status)));
            clearAllButton.classList.toggle('hidden', !jobs.some(job => ['running', 'interrupted'].includes(job.status)));
            zip.classList.toggle('hidden', ready().length < 2);
            const hours = Math.round(state.retentionHours);
            note.textContent = t(hours ? 'jobs_note' : 'jobs_note_forever', { hours });
        }

        list.addEventListener('click', async (e) => {
            const button = e.target.closest('button[data-action]');
            if (!button) return;
            const { id, action } = button.dataset;
            const kept = state.jobs.find(job => job.id === id)?.kept;
            if (action === 'remove' && kept?.done && !await OmniDialog.confirm(t('jobs_remove_interrupted', { count: kept.done }), { action: 'jobs_remove', danger: true })) return;
            button.disabled = true;
            if (action === 'resume') {
                await OmniApi.post(`/api/jobs/${encodeURIComponent(id)}/resume`).catch(error => Toast.error(error.message));
                await refresh();
                button.disabled = false;
                return;
            }
            const body = await remove(id);
            if (body && body.success === false) Toast.error(t(body.error?.code || 'jobs_status_failed', body.error?.message));
        });
        list.addEventListener('toggle', e => {
            if (!e.target.matches('.job-open')) return;
            if (e.target.open) openMenu = e.target.dataset.openId;
            else if (openMenu === e.target.dataset.openId) openMenu = null;
            list.querySelectorAll('.job-open[open]').forEach(menu => { if (menu.dataset.openId !== openMenu) menu.open = false; });
        }, true);
        document.addEventListener('click', e => {
            if (!e.target.closest('.job-open')) list.querySelectorAll('.job-open[open]').forEach(menu => { menu.open = false; });
        });
        document.addEventListener('keydown', e => {
            const menu = e.key === 'Escape' && list.querySelector('.job-open[open]');
            if (!menu) return;
            menu.open = false;
            menu.querySelector('summary').focus();
        });
        clearButton.addEventListener('click', () => clear(false));
        clearAllButton.addEventListener('click', () => clear(true));
        zip.addEventListener('click', () => { location.href = zipUrl(ready().map(job => job.id)); });
        document.addEventListener('languagechange', render);
        subscribe(render);
    }

    document.addEventListener('visibilitychange', () => {
        if (!document.hidden) refresh();
    });
    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('[data-jobs-panel]').forEach(mount);
        refresh();
    });

    return { alerts, notes, unread, refresh, subscribe, remove, zipUrl, showNextSteps, showReviews, takeHandoff, takeHandoffs };
})();
