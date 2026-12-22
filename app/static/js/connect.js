document.documentElement.dataset.theme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
(() => {
    const TEXTS = {
        en: {
            enter: 'Enter the access code', open: 'Open OmniConv',
            where: 'You will find the code on the computer running OmniConv, under "Phone".',
            off: 'Access from other devices is turned off. Turn it on in OmniConv on the computer, under "Phone".',
            trusted: 'Connect only on a network you trust, for example at home. The connection is not encrypted.',
            connect_wrong_code: 'Wrong code. Check it on the computer and try again.',
            connect_blocked: 'Too many wrong codes. Try again in 10 minutes.'
        },
        pl: {
            enter: 'Wpisz kod dostępu', open: 'Otwórz OmniConv',
            where: 'Kod znajdziesz na komputerze z OmniConv, pod przyciskiem „Telefon”.',
            off: 'Dostęp z innych urządzeń jest wyłączony. Włącz go w OmniConv na komputerze, pod przyciskiem „Telefon”.',
            trusted: 'Łącz się tylko w zaufanej sieci, na przykład w domu. Połączenie nie jest szyfrowane.',
            connect_wrong_code: 'Zły kod. Sprawdź go na komputerze i spróbuj ponownie.',
            connect_blocked: 'Za dużo błędnych kodów. Spróbuj ponownie za 10 minut.'
        },
        de: {
            enter: 'Zugangscode eingeben', open: 'OmniConv öffnen',
            where: 'Den Code findest du auf dem Computer mit OmniConv unter „Handy“.',
            off: 'Der Zugriff von anderen Geräten ist aus. Schalte ihn in OmniConv auf dem Computer unter „Handy“ ein.',
            trusted: 'Verbinde dich nur in einem vertrauten Netzwerk, zum Beispiel zu Hause. Die Verbindung ist nicht verschlüsselt.',
            connect_wrong_code: 'Falscher Code. Sieh auf dem Computer nach und versuche es erneut.',
            connect_blocked: 'Zu viele falsche Codes. Versuche es in 10 Minuten erneut.'
        },
        es: {
            enter: 'Escribe el código de acceso',
            open: 'Abrir OmniConv',
            where: 'Encontrarás el código en el ordenador donde funciona OmniConv, en "Teléfono".',
            off: 'El acceso desde otros dispositivos está desactivado. Actívalo en OmniConv en el ordenador, en "Teléfono".',
            trusted: 'Conéctate solo en una red de confianza, por ejemplo en casa. La conexión no está cifrada.',
            connect_wrong_code: 'Código incorrecto. Compruébalo en el ordenador e inténtalo de nuevo.',
            connect_blocked: 'Demasiados códigos incorrectos. Inténtalo de nuevo dentro de 10 minutos.'
        }
    };
    const language = (navigator.language || 'en').slice(0, 2);
    const texts = TEXTS[language] || TEXTS.en;
    document.documentElement.lang = TEXTS[language] ? language : 'en';
    document.querySelectorAll('[data-text]').forEach(el => { el.textContent = texts[el.dataset.text]; });
    const passed = new URLSearchParams(location.hash.slice(1)).get('code');
    const field = document.getElementById('code');
    if (!passed || !field) return;
    history.replaceState(null, '', location.pathname + location.search);
    field.value = passed;
    field.form.requestSubmit();
})();
