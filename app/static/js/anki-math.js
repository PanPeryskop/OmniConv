const AnkiMath = (() => {
    const FORMULA = /\\\([\s\S]+?\\\)/;
    let loading = null;

    function load() {
        loading ||= new Promise((resolve, reject) => {
            window.MathJax = {
                tex: { inlineMath: [['\\(', '\\)']], displayMath: [] },
                options: { enableMenu: false, ignoreHtmlClass: 'no-math' },
                startup: { typeset: false }
            };
            const script = document.createElement('script');
            script.src = document.querySelector('[data-mathjax]').dataset.mathjax;
            script.onload = () => MathJax.startup.promise.then(resolve);
            script.onerror = reject;
            document.head.appendChild(script);
        });
        return loading;
    }

    async function paint(element) {
        if (!FORMULA.test(element.textContent)) return;
        try {
            await load();
            MathJax.typesetClear([element]);
            await MathJax.typesetPromise([element]);
        } catch (e) {}
    }

    return { paint };
})();
