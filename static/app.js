const refreshButton = document.querySelector("#refresh");

async function refreshVideos() {
  refreshButton.disabled = true;
  refreshButton.textContent = "Checking...";
  try {
    const response = await fetch("/api/refresh", { method: "POST" });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "Refresh failed.");
    window.location.reload();
  } catch (error) {
    window.alert(error.message);
  } finally {
    refreshButton.disabled = false;
    refreshButton.textContent = "Check for updates";
  }
}

refreshButton.addEventListener("click", refreshVideos);
