/* ASSP v2 — script.js */

function togglePw(id, btn) {
  const input = document.getElementById(id);
  if (!input) return;
  const hidden = input.type === "password";
  input.type = hidden ? "text" : "password";
  btn.innerHTML = hidden ? '<i class="fa fa-eye-slash"></i>' : '<i class="fa fa-eye"></i>';
}

function showToast(msg, type="info") {
  let container = document.getElementById("toastContainer");
  if (!container) {
    container = document.createElement("div");
    container.id = "toastContainer";
    document.body.appendChild(container);
  }
  const colors = {
    info:    ["rgba(99,102,241,.15)",  "rgba(99,102,241,.4)",  "#818cf8"],
    success: ["rgba(16,185,129,.15)",  "rgba(16,185,129,.4)",  "#34d399"],
    error:   ["rgba(239,68,68,.15)",   "rgba(239,68,68,.4)",   "#f87171"],
  };
  const [bg, border, color] = colors[type] || colors.info;
  const toast = document.createElement("div");
  toast.style.cssText = `
    background:${bg};border:1px solid ${border};color:${color};
    padding:.75rem 1.25rem;border-radius:12px;font-size:.875rem;font-weight:600;
    backdrop-filter:blur(12px);max-width:300px;
    animation:slideIn .3s ease;
  `;
  if (!document.getElementById("toastAnim")) {
    const s = document.createElement("style");
    s.id = "toastAnim";
    s.textContent = `@keyframes slideIn{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:translateY(0)}}`;
    document.head.appendChild(s);
  }
  toast.textContent = msg;
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.transition = "opacity .4s";
    toast.style.opacity = "0";
    setTimeout(() => toast.remove(), 400);
  }, 3500);
}

// Animate progress bars on load
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".progress-bar-fill").forEach(bar => {
    const target = bar.style.width;
    bar.style.width = "0%";
    setTimeout(() => { bar.style.width = target; }, 300);
  });

  // Auto-dismiss alerts
  document.querySelectorAll(".alert").forEach(el => {
    setTimeout(() => {
      el.style.transition = "opacity .5s";
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 500);
    }, 6000);
  });
});