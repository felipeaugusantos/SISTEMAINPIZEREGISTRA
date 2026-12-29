let state = { usuarios: [], permissoes: [], perfis: {} };
function copiarSenhaTemporaria(resposta) {
  const prazo = resposta.expira_em ? `\nVálida até ${new Date(resposta.expira_em).toLocaleString("pt-BR")}.` : "";
  prompt(`Copie a senha temporária e envie por canal seguro.${prazo}\nA pessoa deverá trocar a senha ao entrar. O autenticador MFA continua obrigatório se já estiver ativado.`, resposta.senha_temporaria);
}
const dialog = document.querySelector("#user-dialog"); const form = document.querySelector("#user-form");
const msg = document.querySelector("#users-message");
function csrf() { return decodeURIComponent(document.cookie.split("; ").find(x => x.startsWith("zr_csrf="))?.split("=").slice(1).join("=") || ""); }
function apiError(detail) { if (Array.isArray(detail)) return detail.map(item => { const partes=(item.loc||[]).filter(x=>x!=="body"); const field=partes.map(x=>ROTULOS_CAMPOS[x]||x).join(" → "); return `${field ? `${field}: ` : ""}${item.msg || "valor inválido"}`; }).join("\n"); if (detail && typeof detail === "object") return detail.msg || JSON.stringify(detail); return detail || "Falha na operação"; }
async function api(url, options = {}) { options.headers = { ...(options.headers || {}), "Content-Type": "application/json", "X-CSRF-Token": csrf() }; const r = await fetch(url, options); const p = await r.json().catch(() => ({})); if (!r.ok) { const erro = new Error(apiError(p.detail)); erro.campo = Array.isArray(p.detail) ? p.detail[0]?.loc?.at(-1) : undefined; throw erro; } return p; }
function profileLabel(profile){return {ceo:"CEO",tech:"Tech"}[profile]||profile.charAt(0).toUpperCase()+profile.slice(1)}
function escapeHtml(value) { const el = document.createElement("span"); el.textContent = value ?? ""; return el.innerHTML; }
function matrix(chaves = []) { const perfil=form.elements.perfil.value,financeiro=perfil==="financeiro",total=["ceo","tech"].includes(perfil),bloqueado=financeiro||total; const catalogo=financeiro?state.permissoes.filter(p=>p.chave.startsWith("finance.")):state.permissoes; if(bloqueado) chaves=state.perfis[perfil]||[]; const grupos = Object.groupBy ? Object.groupBy(catalogo, p => p.modulo) : catalogo.reduce((a,p)=>((a[p.modulo]??=[]).push(p),a),{}); document.querySelector("#permission-help").textContent=financeiro?"Perfil restrito: acesso exclusivo a todas as operações do módulo Financeiro.":total?`${profileLabel(perfil)} possui acesso integral. Somente o perfil Tech visualiza Execuções recentes.`:"Marque exatamente os módulos e ações liberados para esta conta."; document.querySelector("#permission-matrix").innerHTML = Object.entries(grupos).map(([m, ps]) => { const todasMarcadas=ps.every(p=>chaves.includes(p.chave)); return `<fieldset><legend><span>${m}</span>${bloqueado?"":`<button type="button" class="toggle-modulo">${todasMarcadas?"Desmarcar tudo":"Marcar tudo"}</button>`}</legend>${ps.map(p => `<label title="${p.descricao}"><input type="checkbox" name="permissoes" value="${p.chave}" ${chaves.includes(p.chave)?"checked":""} ${bloqueado?"disabled":""}> <span><b>${p.nome}</b><small>${p.descricao}</small></span></label>`).join("")}</fieldset>`; }).join(""); }
document.querySelector("#permission-matrix").addEventListener("click", e => { const botao=e.target.closest(".toggle-modulo"); if(!botao) return; const campo=botao.closest("fieldset"); const caixas=[...campo.querySelectorAll('input[type="checkbox"]')]; const marcarTudo=botao.textContent==="Marcar tudo"; caixas.forEach(c=>c.checked=marcarTudo); botao.textContent=marcarTudo?"Desmarcar tudo":"Marcar tudo"; });
let pode = () => false;
function botaoLinha(acao, id, texto, nome) { return `<button class="secondary-button" type="button" data-${acao}="${id}" aria-label="${texto}: ${escapeHtml(nome).replace(/\x22/g, "&quot;")}">${texto}</button>`; }
function render() { document.querySelector("#users-list").innerHTML = state.usuarios.length ? state.usuarios.map(u => `<article class="user-row"><div><strong>${escapeHtml(u.nome)}</strong><span>@${escapeHtml(u.usuario)} · ${escapeHtml(u.email)}</span><small>${escapeHtml(u.cargo) || "Sem cargo informado"}</small></div><div><span class="role-badge">${escapeHtml(profileLabel(u.perfil))}</span><small>${u.sessoes_ativas} sessão(ões) ativa(s)</small></div><div><b class="${u.ativo?"active-user":"blocked-user"}">${u.ativo?"Ativo":"Bloqueado"}</b>${pode("users.manage") ? botaoLinha("edit", u.id, "Editar", u.nome) : ""}${pode("users.reset_password") ? botaoLinha("reset", u.id, "Redefinir senha", u.nome) : ""}${pode("users.revoke_sessions") ? botaoLinha("revoke", u.id, "Revogar sessões", u.nome) : ""}${u.bloqueado_ate && pode("users.manage") ? botaoLinha("unlock", u.id, "Desbloquear", u.nome) : ""}</div></article>`).join("") : '<p class="form-help">Nenhum usuário cadastrado ainda.</p>'; }
function avisar(texto, tipo) { msg.textContent = texto; msg.className = `status-message ${tipo}`; }
function resumoLista() { const somenteConsulta = ["users.manage", "users.reset_password", "users.revoke_sessions"].some(pode) ? "" : " · Somente consulta: sua conta não altera usuários."; return `${state.usuarios.length} usuário(s) cadastrado(s)${somenteConsulta}`; }
async function load(aviso) {
  try {
    const [sessao, dados] = await Promise.all([window.ZRAdminSession.load(), api("/v1/admin/usuarios")]);
    const efetivas = Array.isArray(sessao.permissoes_efetivas) ? sessao.permissoes_efetivas : null;
    pode = chave => efetivas ? efetivas.includes(chave) : sessao.superadmin || sessao.perfil === "administrador" || (sessao.permissoes || []).includes(chave);
    state = dados;
    form.elements.perfil.innerHTML = Object.keys(state.perfis).map(p => `<option value="${p}">${profileLabel(p)}</option>`).join("");
    const novo = document.querySelector("#new-user"); novo.hidden = !pode("users.manage"); novo.disabled = false;
    render(); avisar(aviso || resumoLista(), "success");
  } catch (e) {
    avisar(e.message, "error");
    const repetir = document.createElement("button"); repetir.type = "button"; repetir.className = "secondary-button"; repetir.textContent = "Tentar novamente";
    repetir.onclick = () => { avisar("Carregando usuários…", "loading"); load(); };
    msg.append(" ", repetir);
  }
}
function openUser(u=null) { form.reset(); [...form.elements].forEach(campo => campo.setCustomValidity?.("")); document.querySelector("#user-form-message").textContent=""; document.querySelector("#user-form-title").textContent=u?"Editar usuário":"Novo usuário"; form.elements.id.value=u?.id||""; form.elements.usuario.disabled=!!u; form.elements.nome.value=u?.nome||""; form.elements.usuario.value=u?.usuario||""; form.elements.email.value=u?.email||""; form.elements.cargo.value=u?.cargo||""; form.elements.perfil.value=u?.perfil||"operador"; form.elements.ativo.checked=u?.ativo??true; matrix(u?.permissoes || state.perfis[form.elements.perfil.value] || []); dialog.showModal(); dialog.scrollTop=0; }
form.elements.perfil.addEventListener("change",()=>matrix(state.perfis[form.elements.perfil.value]||[])); document.querySelector("#new-user").onclick=()=>openUser(); document.querySelectorAll("[data-close]").forEach(b=>b.onclick=()=>dialog.close());
document.querySelector("#users-list").addEventListener("click", async e => {
  const botao = e.target.closest("button"); if (!botao) return;
  const { edit, reset, revoke, unlock } = botao.dataset;
  const usuario = state.usuarios.find(u => String(u.id) === String(edit || reset || revoke || unlock)); if (!usuario) return;
  if (edit) return openUser(usuario);
  const propria = String(usuario.id) === String(state.usuario_atual_id);
  if (reset && !confirm(propria ? "Você está redefinindo a SUA PRÓPRIA senha.\n\nAo confirmar, sua sessão será encerrada e você entrará de novo com a senha temporária. Copie-a antes de fechar o aviso. Continuar?" : `Redefinir a senha de ${usuario.nome}?`)) return;
  if (revoke && !confirm(`Revogar todas as sessões de ${usuario.nome}?`)) return;
  botao.disabled = true;
  try {
    if (reset) {
      const r = await api(`/v1/admin/usuarios/${usuario.id}/redefinir-senha`, { method: "POST" });
      copiarSenhaTemporaria(r);
      if (propria) { location.href="/login"; return; }
      await load(`Senha de ${usuario.nome} redefinida.`);
    }
    if (revoke) { await api(`/v1/admin/usuarios/${usuario.id}/revogar-sessoes`, { method: "POST" }); await load(`Sessões de ${usuario.nome} revogadas.`); }
    if (unlock) { await api(`/v1/admin/usuarios/${usuario.id}/desbloquear`, { method: "POST" }); await load(`${usuario.nome} desbloqueado(a).`); }
  } catch (err) { alert(err.message); } finally { botao.disabled = false; }
});
const ROTULOS_CAMPOS = { nome: "Nome", usuario: "Usuário", email: "E-mail", cargo: "Cargo", perfil: "Perfil", permissoes: "Permissões" };
form.addEventListener("input", e => e.target.setCustomValidity?.(""));
form.addEventListener("submit", async e => {
  e.preventDefault();
  const salvar = form.querySelector('[type="submit"]'); if (salvar.disabled) return;
  const d = Object.fromEntries(new FormData(form)), perfil = form.elements.perfil.value, fixo = ["financeiro", "ceo", "tech"].includes(perfil);
  d.permissoes = fixo ? [...(state.perfis[perfil] || [])] : [...form.querySelectorAll('[name="permissoes"]:checked')].map(x => x.value);
  d.ativo = form.elements.ativo.checked; const id = d.id; delete d.id; if (!id) delete d.ativo;
  const status = document.querySelector("#user-form-message"); status.textContent = "Salvando…"; status.className = "status-message loading";
  salvar.disabled = true;
  try {
    const r = await api(id ? `/v1/admin/usuarios/${id}` : "/v1/admin/usuarios", { method: id ? "PATCH" : "POST", body: JSON.stringify(d) });
    dialog.close(); await load("Acesso salvo."); if (r.senha_temporaria) copiarSenhaTemporaria(r);
  } catch (err) {
    status.textContent = err.message; status.className = "status-message error";
    const campo = err.campo && form.elements[err.campo];
    if (campo?.setCustomValidity) { campo.setCustomValidity(err.message); campo.reportValidity(); }
  } finally { salvar.disabled = false; }
});
load();
