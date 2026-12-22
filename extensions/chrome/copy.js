const COPY_PAGE = "copy.html";
let copyPage = null;

async function openCopyPage() {
    const open = await browser.runtime.getContexts({ contextTypes: ["OFFSCREEN_DOCUMENT"] });
    if (!open.length) await browser.offscreen.createDocument({ url: COPY_PAGE, reasons: ["CLIPBOARD"], justification: "Copy recognized text" });
}

globalThis.copyInChrome = async text => {
    copyPage = copyPage || openCopyPage().finally(() => { copyPage = null; });
    await copyPage;
    if (!await browser.runtime.sendMessage({ type: "copy-text", text })) throw new Error("Copy failed");
};
