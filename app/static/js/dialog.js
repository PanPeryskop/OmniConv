const OmniDialog = (() => {
    let queue = Promise.resolve(false);

    function open(message, action, danger) {
        return new Promise(resolve => {
            const dialog = document.createElement('dialog');
            dialog.className = 'ask-dialog';
            dialog.setAttribute('aria-labelledby', 'askMessage');
            dialog.innerHTML = `
                <p class="ask-message" id="askMessage"></p>
                <div class="ask-actions">
                    <button type="button" class="btn btn-ghost" data-answer="no">${escapeHtml(t('cancel'))}</button>
                    <button type="button" class="btn ${danger ? 'btn-destructive' : 'btn-primary'}" data-answer="yes">${escapeHtml(t(action))}</button>
                </div>`;
            dialog.querySelector('.ask-message').textContent = message;
            const opener = document.activeElement;
            let answer = false;
            dialog.addEventListener('click', e => {
                const button = e.target.closest('[data-answer]');
                if (!button && e.target !== dialog) return;
                answer = button?.dataset.answer === 'yes';
                dialog.close();
            });
            dialog.addEventListener('keydown', e => e.stopPropagation());
            dialog.addEventListener('close', () => {
                dialog.remove();
                if (opener?.isConnected) opener.focus();
                resolve(answer);
            });
            document.body.append(dialog);
            dialog.showModal();
            dialog.querySelector(`[data-answer="${danger ? 'no' : 'yes'}"]`).focus();
        });
    }

    function confirm(message, { action = 'dialog_continue', danger = false } = {}) {
        queue = queue.then(() => open(message, action, danger));
        return queue;
    }

    return { confirm };
})();
