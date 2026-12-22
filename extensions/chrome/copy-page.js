browser.runtime.onMessage.addListener((message, sender, answer) => {
    if (!message || message.type !== "copy-text") return;
    const field = document.getElementById("text");
    field.value = message.text;
    field.select();
    answer(document.execCommand("copy"));
});
