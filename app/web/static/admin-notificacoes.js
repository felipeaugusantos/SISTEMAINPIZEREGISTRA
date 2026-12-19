function formatDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" }).format(new Date(value));
}

function escapeHtml(value) {
  const element = document.createElement("span");
  element.textContent = value ?? "";
  return element.innerHTML;
}

const state = { itens: [], apenasNaoLidas: true };
const list = document.querySelector("#notif-page-list");
const message = document.querySelector("#notif-page-message");
const filtroTodas = document.querySelector("#notif-filter-todas");

function severidadeClasse(item) {
  return { info: "info", aviso: "warn", critico: "danger", critica: "danger" }[item.severidade] || "info";
}

// Achado do usuário (21/09/2026): "mensagem_portal" (mensagem não lida do
// cliente) virava "Sistema" aqui -- o rótulo era um binário jurídico/sistema
// que nunca previa uma terceira fonte.
const FONTE_LABELS = { juridico: "Jurídico", sistema: "Sistema", mensagem_portal: "Mensagem" };
function linha(item) {
  const sev = severidadeClasse(item);
  const fonte = FONTE_LABELS[item.fonte] || "Sistema";
  const acaoLabel = item.lida ? "Marcar como não lida" : "Marcar como lida";
  const acaoAlvo = item.lida ? "nao-lida" : "lida";
  const sistema = item.fonte === "sistema";
  const status = sistema && item.resolvida ? " · Resolvido" : `${item.lida ? " · Lida" : ""}${sistema ? " · Em aberto" : ""}`;
  const podeMarcar = item.pode_alterar_leitura !== false && !item.resolvida && !(item.fonte === "mensagem_portal" && item.lida);
  const podeResolver = sistema && item.pode_resolver === true && !item.resolvida;
  return `<li class="${item.lida && (!sistema || item.resolvida) ? "notif-lida" : ""}">
    <a href="${item.url || "#"}" data-nav="1">
      <span class="notif-dot sev-${sev}" aria-hidden="true"></span>
      <div>
        <strong>${escapeHtml(item.titulo)}</strong>
        <p>${escapeHtml(item.mensagem)}</p>
        <small>${fonte} · ${formatDate(item.criado_em)}${status}</small>
      </div>
    </a>
    ${podeMarcar || podeResolver ? `<div class="notif-item-actions">
      ${podeMarcar ? `<button type="button" class="secondary-button notif-toggle" data-fonte="${item.fonte}" data-id="${item.id}" data-alvo="${acaoAlvo}">${acaoLabel}</button>` : ""}
      ${podeResolver ? `<button type="button" class="secondary-button notif-resolver" data-id="${item.id}">Resolver alerta</button>` : ""}
    </div>` : ""}
  </li>`;
}

function render() {
  list.innerHTML = state.itens.length
    ? state.itens.map(linha).join("")
    : `<li class="notif-empty">${state.apenasNaoLidas ? "Nenhuma notificação não lida." : "Nenhuma notificação encontrada."}</li>`;
}

async function carregar() {
  message.textContent = "Carregando notificações…";
  message.className = "status-message loading";
  try {
    const resposta = await fetch(`/v1/admin/notificacoes?todas=${!state.apenasNaoLidas}&limite=200`);
    if (!resposta.ok) throw new Error("Falha ao carregar notificações");
    const dados = await resposta.json();
    state.itens = dados.itens;
    render();
    if (dados.total_itens === 0) {
      message.textContent = state.apenasNaoLidas ? "Nenhuma notificação não lida." : "Nenhuma notificação encontrada.";
    } else {
      const naoLidas = dados.total === 1 ? "1 notificação não lida" : `${dados.total} notificações não lidas`;
      message.textContent = state.apenasNaoLidas ? `${naoLidas}.` : `${dados.total_itens} na lista · ${naoLidas}.`;
    }
    message.className = "status-message success";
  } catch (erro) {
    message.textContent = erro.message;
    message.className = "status-message error";
  }
}

let acaoPendente = false;
async function alterarNotificacoes(url, confirmacao = "") {
  if (acaoPendente) return;
  acaoPendente = true;
  const controles = [...document.querySelectorAll('.notif-toggle, .notif-resolver, #notif-marcar-todas-lidas, #notif-marcar-todas-nao-lidas, #notif-filter-todas')]
    .map(elemento => ({ elemento, disabled: elemento.disabled }));
  controles.forEach(({ elemento }) => { elemento.disabled = true; });
  message.textContent = "Atualizando notificações…";
  message.className = "status-message loading";
  try {
    const resposta = await fetch(url, { method: "POST" });
    if (!resposta.ok) {
      const dados = await resposta.json().catch(() => ({}));
      throw new Error(typeof dados.detail === "string" ? dados.detail : "Não foi possível atualizar as notificações.");
    }
    await Promise.all([carregar(), window.ZRAlertasOperacionais?.atualizar()]);
    if (confirmacao && message.classList.contains("success")) {
      message.textContent = `${confirmacao} ${message.textContent}`;
    }
  } catch (erro) {
    message.textContent = erro.message || "Não foi possível atualizar as notificações.";
    message.className = "status-message error";
  } finally {
    acaoPendente = false;
    controles.forEach(({ elemento, disabled }) => { elemento.disabled = disabled; });
  }
}

list.addEventListener("click", async (event) => {
  const resolver = event.target.closest(".notif-resolver");
  if (resolver) {
    if (!acaoPendente && window.confirm("O problema já foi resolvido? Isso encerra o alerta para toda a equipe.")) {
      await alterarNotificacoes(`/v1/admin/notificacoes/sistema/${encodeURIComponent(resolver.dataset.id)}/resolver`, "Alerta resolvido.");
    }
    return;
  }
  const botao = event.target.closest(".notif-toggle");
  if (botao) {
    event.preventDefault();
    const { fonte, id, alvo } = botao.dataset;
    await alterarNotificacoes(`/v1/admin/notificacoes/${encodeURIComponent(fonte)}/${encodeURIComponent(id)}/${alvo}`);
    return;
  }
  const link = event.target.closest('a[data-nav="1"]');
  if (link && link.getAttribute("href") && link.getAttribute("href") !== "#") {
    window.location.href = link.getAttribute("href");
  }
});

filtroTodas.addEventListener("change", () => {
  state.apenasNaoLidas = !filtroTodas.checked;
  carregar();
});

document.querySelector("#notif-marcar-todas-lidas").addEventListener("click", async () => {
  await alterarNotificacoes("/v1/admin/notificacoes/marcar-todas?lida=true");
});

document.querySelector("#notif-marcar-todas-nao-lidas").addEventListener("click", async () => {
  await alterarNotificacoes("/v1/admin/notificacoes/marcar-todas?lida=false");
});

carregar();
