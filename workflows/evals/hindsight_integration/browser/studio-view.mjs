// Observation only: no transport, timers or product state are replaced.
export function installUi() {
  window.__adeReadStudio = () => {
    const $ = (selector) => document.querySelector(selector);
    return {
      selected: new URL(location.href).searchParams.get("conversation"),
      listed: $(".studio-session[aria-current=page] strong")?.textContent,
      title: $(".studio-conversation-heading h2")?.textContent,
      status: $(".studio-conversation-heading .studio-status")?.textContent,
      disabled: $("#studio-message")?.disabled,
      actionBusy: $(".studio-conversation-heading button")?.disabled,
      alerts: document.querySelectorAll(".agent-studio-root [role=alert]:not(.studio-relationship-memory *)").length,
      memoryAlerts: document.querySelectorAll(".studio-relationship-memory [role=alert]").length,
      warnings: document.querySelectorAll(".studio-conversation [role=status]").length,
      streamWarning: Boolean($(".studio-stream-warning")),
      runError: Boolean($(".studio-run-error")),
      messages: [...document.querySelectorAll(".studio-message-list > article")].map((node) => ({
        id: node.id.replace(/^message-/, ""), text: node.querySelector(":scope > p")?.textContent,
        role: node.classList.contains("studio-message-user") ? "user" : "assistant",
        activity: node.querySelector(".studio-turn-activity > small")?.textContent,
      })),
    };
  };
}
