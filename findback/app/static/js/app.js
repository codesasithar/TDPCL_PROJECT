/* FindBack Interactive Client Helpers & Fluid Glass Effects */

window.FindBack = (function () {
  function showToast(message, type = "info") {
    const container = document.getElementById("toast-container");
    if (!container) return;

    const palette = {
      success: {
        cls: "bg-teal-950/85 text-white border-teal-400/35",
        dot: "bg-teal-400",
      },
      error: {
        cls: "bg-rose-950/85 text-white border-rose-400/35",
        dot: "bg-rose-400",
      },
      info: {
        cls: "bg-slate-900/85 text-white border-white/20",
        dot: "bg-sky-400",
      },
    };

    const style = palette[type] || palette.info;
    const el = document.createElement("div");
    el.className = `toast-animate glass-toast pointer-events-auto flex items-center gap-3 px-4 py-3 rounded-2xl border text-sm font-medium max-w-sm ${style.cls}`;
    el.innerHTML = `<span class="w-2.5 h-2.5 rounded-full shrink-0 ${style.dot} shadow-[0_0_10px_currentColor]"></span><span class="flex-1 leading-snug">${escapeHtml(message)}</span>`;
    container.appendChild(el);

    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transform = "translateY(8px) scale(0.96)";
      el.style.transition = "opacity 0.26s ease, transform 0.26s ease";
      setTimeout(() => el.remove(), 270);
    }, 3600);
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  async function apiJson(url, method = "POST", body = null) {
    const opts = {
      method,
      headers: { "Content-Type": "application/json" },
    };
    if (body !== null) {
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    let data = {};
    try {
      data = await res.json();
    } catch (_) {}
    if (!res.ok) {
      throw new Error(data.detail || "Something went wrong. Please try again.");
    }
    return data;
  }

  async function logout() {
    try {
      await apiJson("/api/auth/logout", "POST");
      window.location.href = "/";
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function demoLogin(role) {
    try {
      const data = await apiJson("/api/auth/demo", "POST", { role });
      showToast(`Signed in as ${data.user.full_name}`, "success");
      setTimeout(() => {
        window.location.href = data.redirect || "/dashboard";
      }, 300);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function lookupCode(rawCode) {
    const code = (rawCode || "").trim();
    if (!code) {
      showToast("Enter or scan a FindBack QR code first.", "error");
      return;
    }
    try {
      if (code.startsWith("http://") || code.startsWith("https://")) {
        const parsed = new URL(code);
        if (parsed.origin === window.location.origin) {
          window.location.href = parsed.pathname + parsed.search;
          return;
        }
      }
    } catch (_) {}

    try {
      const data = await apiJson(`/api/lookup/${encodeURIComponent(code)}`, "GET");
      if (data.redirect) {
        window.location.href = data.redirect;
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function markAllNotificationsRead() {
    try {
      await apiJson("/api/notifications/read-all", "POST");
      showToast("All notifications marked as read.", "success");
      setTimeout(() => window.location.reload(), 300);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function updateItemStatus(itemId, status, custodyLocation = null) {
    const payload = {};
    if (status) payload.status = status;
    if (custodyLocation !== null) payload.custody_location = custodyLocation;
    try {
      await apiJson(`/api/items/${itemId}/status`, "PATCH", payload);
      showToast("Item status updated.", "success");
      setTimeout(() => window.location.reload(), 350);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function decideClaim(claimId, decision) {
    try {
      const data = await apiJson(`/api/claims/${claimId}/decision`, "POST", { decision });
      if (decision === "approve") {
        showToast(`Claim approved! Handover QR ${data.handover_code} generated.`, "success");
      } else {
        showToast("Claim declined.", "info");
      }
      setTimeout(() => window.location.reload(), 450);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function verifyHandover(code, pin = "") {
    try {
      const data = await apiJson("/api/handover/verify", "POST", {
        handover_code: code,
        pin: pin,
      });
      showToast(`Verified! '${data.item_title}' marked as Recovered.`, "success");
      setTimeout(() => window.location.reload(), 550);
      return data;
    } catch (err) {
      showToast(err.message, "error");
      return null;
    }
  }

  return {
    showToast,
    escapeHtml,
    apiJson,
    logout,
    demoLogin,
    lookupCode,
    markAllNotificationsRead,
    updateItemStatus,
    decideClaim,
    verifyHandover,
  };
})();

document.addEventListener("DOMContentLoaded", () => {
  if (window.lucide) {
    window.lucide.createIcons();
  }

  // Elevate floating glass header subtly on scroll
  const headerShell = document.getElementById("glass-header-shell");
  if (headerShell) {
    const onScroll = () => {
      headerShell.classList.toggle("is-scrolled", window.scrollY > 12);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  // Pointer-reactive specular glass highlight on .fb-card surfaces (desktop fine pointers)
  const supportsHover = window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches;
  const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (supportsHover && !reducedMotion) {
    document.addEventListener(
      "pointermove",
      (e) => {
        const card = e.target && e.target.closest ? e.target.closest(".fb-card") : null;
        if (!card) return;
        const rect = card.getBoundingClientRect();
        card.style.setProperty("--mx", `${e.clientX - rect.left}px`);
        card.style.setProperty("--my", `${e.clientY - rect.top}px`);
      },
      { passive: true }
    );
  }
});
