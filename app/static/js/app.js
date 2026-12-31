/* TaskPilot UI interactions (no frameworks or external calls required) */

document.addEventListener("DOMContentLoaded", () => {
  // Mobile sidebar drawer
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebarBackdrop");
  const menuBtn = document.getElementById("mobileMenuBtn");

  const closeSidebar = () => {
    sidebar?.classList.remove("open");
    backdrop?.classList.remove("open");
  };

  menuBtn?.addEventListener("click", () => {
    sidebar?.classList.toggle("open");
    backdrop?.classList.toggle("open");
  });

  backdrop?.addEventListener("click", closeSidebar);

  // Modal open/close
  const openModal = (id) => {
    const el = document.getElementById(id);
    if (el) {
      el.hidden = false;
      const firstInput = el.querySelector("input:not([type='hidden']), textarea, select");
      if (firstInput) firstInput.focus();
    }
  };

  const closeAllModals = () => {
    document.querySelectorAll(".modal-overlay").forEach((el) => {
      el.hidden = true;
    });
  };

  document.querySelectorAll("[data-modal-open]").forEach((btn) => {
    btn.addEventListener("click", () => openModal(btn.getAttribute("data-modal-open")));
  });

  document.querySelectorAll("[data-modal-close]").forEach((btn) => {
    btn.addEventListener("click", closeAllModals);
  });

  document.querySelectorAll(".modal-overlay").forEach((overlay) => {
    overlay.addEventListener("click", (event) => {
      if (event.target === overlay) closeAllModals();
    });
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeAllModals();
      closeSidebar();
    }
  });

  // Confirm destructive actions
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      const message = form.getAttribute("data-confirm");
      if (message && !window.confirm(message)) {
        event.preventDefault();
      }
    });
  });

  // Dismissible alerts
  document.querySelectorAll(".alert-close").forEach((btn) => {
    btn.addEventListener("click", () => btn.closest(".alert")?.remove());
  });

  // Auto-dismiss success flash banners after 5 seconds
  document.querySelectorAll(".alert[data-auto-dismiss]").forEach((alert) => {
    window.setTimeout(() => {
      alert.style.transition = "opacity 0.25s ease";
      alert.style.opacity = "0";
      window.setTimeout(() => alert.remove(), 260);
    }, 5000);
  });
});
