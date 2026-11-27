const params = new URLSearchParams(window.location.search);
const url = params.get("url") || "";
const downloadId = Number(params.get("id"));
const token = params.get("token") || "";
const urlLabel = document.getElementById("url");
const result = document.getElementById("result");

urlLabel.textContent = url;

document.getElementById("start").addEventListener("click", async () => {
  result.textContent = "Starting Aurelia...";
  try {
    const response = await fetch("http://127.0.0.1:8765/capture", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Aurelia-Token": token },
      body: JSON.stringify({ url })
    });
    if (!response.ok) throw new Error("Aurelia bridge rejected the request");
    if (Number.isInteger(downloadId)) chrome.downloads.cancel(downloadId);
    result.textContent = "Started. You can close this tab.";
  } catch (error) {
    result.textContent = "Start Aurelia or keep the browser download.";
  }
});

document.getElementById("keep").addEventListener("click", () => {
  result.textContent = "Browser download kept.";
});
