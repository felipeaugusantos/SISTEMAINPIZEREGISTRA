(() => {
  "use strict";

  const grid = document.querySelector("#reports-grid");
  const status = document.querySelector("#reports-access-state");
  const message = document.querySelector("#reports-access-message");
  const retry = document.querySelector("#reports-retry");

  function showReports(user) {
    const effective = Array.isArray(user.permissoes_efetivas) ? user.permissoes_efetivas : null;
    const permissions = new Set(effective || (Array.isArray(user.permissoes) ? user.permissoes : []));
    const unrestricted = effective === null && (user.perfil === "administrador" || user.superadmin === true);
    let visible = 0;
    grid.querySelectorAll("[data-report-permissions]").forEach(card => {
      const required = card.dataset.reportPermissions.split(",").filter(Boolean);
      if (!unrestricted && !required.some(permission => permissions.has(permission))) return;

      card.querySelectorAll("[data-link-permission]").forEach(link => {
        if (!unrestricted && !permissions.has(link.dataset.linkPermission)) link.hidden = true;
      });
      card.hidden = false;
      visible++;
    });
    return visible;
  }

  let loading = false;
  async function loadReports(requested = false) {
    if (loading) return;
    loading = true;
    grid.setAttribute("aria-busy", "true");
    message.textContent = "Carregando relatórios…";
    retry.disabled = true;
    try {
      const user = await window.ZRAdminSession.load();
      const visible = showReports(user);
      retry.hidden = true;
      if (visible) {
        status.hidden = true;
        if (requested) document.querySelector("#reports-priority-title").focus();
      } else {
        message.textContent = "Nenhum relatório está disponível para o seu perfil.";
      }
    } catch (error) {
      if (error?.status === 401) {
        // A navegação por sessão expirada fica a cargo do cabeçalho compartilhado.
        message.textContent = "Sua sessão expirou. Entre novamente para acessar os relatórios.";
        retry.hidden = true;
      } else if (error?.status === 403) {
        message.textContent = "Não foi possível autorizar o acesso aos relatórios.";
        retry.hidden = true;
      } else {
        message.textContent = "Não foi possível carregar os relatórios. Tente novamente.";
        retry.hidden = false;
      }
    } finally {
      grid.setAttribute("aria-busy", "false");
      retry.disabled = false;
      loading = false;
      if (requested && !retry.hidden) retry.focus();
    }
  }

  retry.addEventListener("click", () => loadReports(true));
  loadReports();
})();
