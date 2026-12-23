# -*- coding: utf-8 -*-
import json
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

BASE_URL_SIAPE = (
    "https://siape.sead.pi.gov.br/adm/sead/gerencial/gerencial/"
    "integracao-sistema-financeiro-siafe/informacoes-a-transmitir/"
    "evento-transmissao/{id_evento}/alterar"
)

STATUS_DESTINO_OPCOES = {
    "Transmitido": "T",
    "Pendente": "P",
    "Aberto": "A",
    "Inconsistente de Cadastro": "I",
    "Outras Inconsistências": "O",
    "Validado": "V",
    "Fechado": "F",
    "Excluído": "X",
}

MAPEAMENTO_TIPOS = {
    "V1": "COLABORADOR",
    "V2": "CREDITO",
    "V3": "ORÇAMENTÁRIO",
    "V4": "PATRONAL",
}


def _condicao_mes_siafe(ano_selecionado, mes_chave):
    ano_int = int(ano_selecionado)
    mes_int = int(mes_chave)
    if mes_int == 13:
        return (
            f"ANO = {ano_int} AND ("
            f"(MES = 12 AND ("
            f"UPPER(NVL(CHAVE_FOLHA, '')) LIKE '%13/%' "
            f"OR UPPER(NVL(CHAVE_FOLHA, '')) LIKE '%13-%' "
            f"OR UPPER(NVL(CHAVE_FOLHA, '')) LIKE '%GRAT%' "
            f"OR UPPER(NVL(CHAVE_FOLHA, '')) LIKE '%DECIMO%'"
            f")) OR MES = 13)"
        )
    return f"ANO = {ano_int} AND MES = {mes_int}"


def _buscar_erros_siafe(conn, ano, mes, filtrar_periodo=True):
    where_periodo = f" AND {_condicao_mes_siafe(ano, mes)}" if filtrar_periodo else ""

    sql = f"""
        SELECT
            sei.ID_SIAFE_EVENTO_INTEGRACAO AS ID_EVENTO,
            sei.CHAVE_FOLHA,
            sei.RECIBO,
            sei.IND_TIPO_REQUISICAO AS TIPO_REQ,
            sei.STATUS_VOBYS,
            sei.ANO,
            sei.MES,
            (
                SELECT LISTAGG(soe.DESCRICAO, ' | ') WITHIN GROUP (ORDER BY soe.ID_SIAFE_OCORRENCIA_EVENTO)
                FROM sw_publico.Siafe_Ocorrencia_Evento soe
                WHERE soe.id_siafe_evento_integracao = sei.id_siafe_evento_integracao
            ) AS MOTIVO_ERRO
        FROM sw_publico.SIAFE_EVENTO_INTEGRACAO sei
        WHERE UPPER(TRIM(sei.STATUS_VOBYS)) = 'E'
          {where_periodo}
        ORDER BY sei.ID_SIAFE_EVENTO_INTEGRACAO DESC
    """

    cur = conn.cursor()
    try:
        cur.execute(sql)
        cols = [c[0].upper() for c in cur.description]
        rows = cur.fetchall()
        return pd.DataFrame(rows, columns=cols)
    finally:
        cur.close()


def _gerar_userscript_opcao1(status_alvo: str, fechar_aba: bool = True) -> str:
    fechar_js = "true" if fechar_aba else "false"
    return f"""// ==UserScript==
// @name         SIAPE - Alterar Status (v1.4 Fila + Auto)
// @namespace    ntgd.bixito.siape
// @version      1.4
// @match        https://siape.sead.pi.gov.br/adm/sead/gerencial/gerencial/integracao-sistema-financeiro-siafe/informacoes-a-transmitir/evento-transmissao/*/alterar*
// @grant        window.close
// @run-at       document-idle
// ==/UserScript==

(function () {{
  const STATUS_ALVO = {json.dumps(status_alvo, ensure_ascii=False)};
  const FECHAR_ABA_APOS_SUCESSO = {fechar_js};

  const matchId = window.location.pathname.match(/evento-transmissao\\/(\\d+)\\/alterar/);
  const eventoId = matchId ? matchId[1] : "desconhecido";
  const lockKey = "bixito_siape_done_" + eventoId;

  function mostrarAviso(texto, cor = "#1565c0") {{
    const id = "bixito-aviso-siape";
    let el = document.getElementById(id);
    if (!el) {{
      el = document.createElement("div");
      el.id = id;
      el.style.cssText = [
        "position:fixed",
        "top:12px",
        "right:12px",
        "z-index:99999",
        "padding:10px 14px",
        "border-radius:8px",
        "color:#fff",
        "font-family:sans-serif",
        "font-size:13px",
        "font-weight:600",
        "box-shadow:0 4px 12px rgba(0,0,0,0.2)",
      ].join(";");
      document.body.appendChild(el);
    }}
    el.style.background = cor;
    el.textContent = texto;
  }}

  if (sessionStorage.getItem(lockKey) === "1") {{
    mostrarAviso(`Evento ${{eventoId}} já processado nesta sessão.`, "#2e7d32");
    if (FECHAR_ABA_APOS_SUCESSO) {{
      setTimeout(() => {{
        try {{ window.close(); }} catch (_) {{}}
      }}, 800);
    }}
    return;
  }}

  function fecharAbaComFallback() {{
    try {{
      window.close();
    }} catch (_) {{}}

    setTimeout(() => {{
      if (!window.closed) {{
        try {{
          window.open("", "_self");
          window.close();
        }} catch (_) {{}}
      }}
    }}, 800);

    setTimeout(() => {{
      if (!window.closed) {{
        mostrarAviso(
          `Evento ${{eventoId}} confirmado. Feche a aba (Ctrl+W).`,
          "#2e7d32"
        );
      }}
    }}, 1800);
  }}

  function buscarBotao(regex) {{
    const candidatos = Array.from(
      document.querySelectorAll("button, input[type='button'], input[type='submit'], [role='button'], a.btn")
    );
    return candidatos.find((el) => {{
      const txt = (el.textContent || el.value || "").replace(/\\s+/g, " ").trim();
      const visivel = el.offsetParent !== null || el.getClientRects().length > 0;
      return visivel && regex.test(txt);
    }});
  }}

  let jaGravou = false;
  let clicouGravar = false;
  let jaConfirmou = false;
  let tentativas = 0;
  const maxTentativas = 60; // ~24 segundos

  const timer = setInterval(() => {{
    tentativas += 1;

    if (!jaGravou) {{
      const select = document.querySelector("select");
      const btnGravar = buscarBotao(/\\bgravar\\b/i);

      if (select && btnGravar) {{
        const opt = Array.from(select.options).find(
          (o) => (o.textContent || "").trim().toLowerCase() === STATUS_ALVO.toLowerCase()
        );

        if (opt) {{
          select.value = opt.value;
          select.dispatchEvent(new Event("input", {{ bubbles: true }}));
          select.dispatchEvent(new Event("change", {{ bubbles: true }}));
          select.style.outline = "3px solid #2e7d32";

          jaGravou = true;
          clicouGravar = true;
          mostrarAviso(`[${{eventoId}}] "${{STATUS_ALVO}}" -> Gravar...`, "#1565c0");
          setTimeout(() => btnGravar.click(), 300);
          return;
        }}
      }}
    }}

    if (clicouGravar && !jaConfirmou) {{
      const btnConf = buscarBotao(/sim,\\s*confirm[ao]/i);

      if (btnConf) {{
        jaConfirmou = true;
        sessionStorage.setItem(lockKey, "1");
        clearInterval(timer);
        mostrarAviso(`[${{eventoId}}] Confirmando...`, "#2e7d32");
        setTimeout(() => {{
          btnConf.click();
          if (FECHAR_ABA_APOS_SUCESSO) {{
            setTimeout(fecharAbaComFallback, 2200);
          }}
        }}, 300);
        return;
      }}
    }}

    if (tentativas >= maxTentativas) {{
      clearInterval(timer);
      mostrarAviso(`[${{eventoId}}] Tempo esgotado. Verifique manualmente.`, "#c62828");
    }}
  }}, 400);
}})();
"""


def _gerar_script_playwright_opcao2(fila: list) -> str:
    fila_json = json.dumps(fila, indent=2, ensure_ascii=False)
    return f"""# pip install playwright
from playwright.sync_api import sync_playwright

FILA = {fila_json}

with sync_playwright() as p:
    ctx = p.chromium.launch_persistent_context(
        user_data_dir=r"C:\\temp\\chrome-siape-teste",
        headless=False,
    )
    page = ctx.new_page()

    for idx, item in enumerate(FILA, start=1):
        print(f"[{{idx}}/{{len(FILA)}}] Abrindo evento {{item['id_evento']}} -> {{item['status_destino']}}")
        page.goto(item["url"], wait_until="networkidle")
        if idx == 1:
            input("Confirme que a sessão SIAPE está ativa e a tela carregou, depois ENTER...")

        page.locator("select").first.select_option(label=item["status_destino"])
        page.get_by_role("button", name="Gravar").click()
        page.get_by_role("button", name="Sim, confirmo").click()
        page.wait_for_timeout(2000)

    ctx.close()
"""


def _render_disparador_lote(urls: list, tamanho_lote: int, intervalo_seg: float):
    urls_json = json.dumps(urls)
    html = f"""
    <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin:6px 0;">
      <button id="btnStartLote" style="padding:8px 14px; border-radius:6px; border:0; background:#1b5e20; color:#fff; font-weight:600; cursor:pointer;">
        🚀 Disparar {len(urls)} URLs em lote
      </button>
      <button id="btnStopLote" style="padding:8px 12px; border-radius:6px; border:0; background:#b71c1c; color:#fff; font-weight:600; cursor:pointer;">
        ⏹ Parar
      </button>
      <span id="statusLote" style="font-family:sans-serif; font-size:13px; color:#333;">
        Aguardando disparo...
      </span>
    </div>
    <script>
      (function() {{
        const urls = {urls_json};
        const batchSize = {int(tamanho_lote)};
        const delayMs = {int(intervalo_seg * 1000)};
        let idx = 0;
        let timer = null;
        let bloqueado = false;

        const statusEl = document.getElementById("statusLote");

        function proximoLote() {{
          if (idx >= urls.length) {{
            statusEl.textContent = `Concluído: ${{urls.length}} URL(s) disparada(s).`;
            return;
          }}
          const slice = urls.slice(idx, idx + batchSize);
          slice.forEach((u) => {{
            const win = window.open(u, "_blank");
            if (!win) bloqueado = true;
          }});
          idx += slice.length;
          if (bloqueado) {{
            statusEl.textContent = "Chrome bloqueou pop-ups. Permita pop-ups para este endereço e tente novamente.";
            return;
          }}
          statusEl.textContent = `Disparadas ${{idx}} / ${{urls.length}}...`;
          timer = setTimeout(proximoLote, delayMs);
        }}

        document.getElementById("btnStartLote").onclick = () => {{
          clearTimeout(timer);
          idx = 0;
          bloqueado = false;
          proximoLote();
        }};

        document.getElementById("btnStopLote").onclick = () => {{
          clearTimeout(timer);
          statusEl.textContent = `Interrompido em ${{idx}} / ${{urls.length}}.`;
        }};
      }})();
    </script>
    """
    components.html(html, height=56)


def render(conn, ano, mes, sub_opcao=None):
    st.markdown(
        """
        <style>
            .block-container { padding-top: 1rem !important; padding-bottom: 1rem !important; }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.title(".. Alterar Status SIAFE (Erro → Destino)")
    st.caption(
        "Selecione **1 ou mais registros** na coluna **EXECUTAR**, escolha o **Status destino** "
        "e dispare em lote ou exporte a fila."
    )

    if conn is None:
        st.error("Conexão com o banco Oracle indisponível.")
        return

    col_dest, col_per, col_tipo, col_btn = st.columns([1.5, 1.2, 1.3, 0.8])

    with col_dest:
        opcoes_rotulo = list(STATUS_DESTINO_OPCOES.keys())
        status_destino_label = st.selectbox(
            "Alterar itens para qual STATUS?",
            options=opcoes_rotulo,
            index=0,
            key="siafe_status_destino_label",
        )
        codigo_destino = STATUS_DESTINO_OPCOES[status_destino_label]

    with col_per:
        filtrar_periodo = st.checkbox(
            f"Filtrar {int(mes):02d}/{int(ano)}",
            value=True,
            key="siafe_filtrar_periodo",
        )

    with col_tipo:
        tipo_filtro = st.selectbox(
            "Tipo Requisição",
            options=["TODOS", "COLABORADOR", "CREDITO", "ORÇAMENTÁRIO", "PATRONAL"],
            index=0,
            key="siafe_tipo_filtro",
        )

    with col_btn:
        st.markdown("<div style='height: 1.6rem;'></div>", unsafe_allow_html=True)
        if st.button("🔄 Atualizar", width="stretch", key="siafe_btn_atualizar"):
            st.cache_data.clear()
            st.rerun()

    try:
        df = _buscar_erros_siafe(conn, ano, mes, filtrar_periodo=filtrar_periodo)
    except Exception as e:
        st.error(f"Erro ao consultar registros em ERRO: {e}")
        return

    if df.empty:
        st.info("Nenhum registro com status **ERRO** encontrado para o filtro selecionado.")
        return

    df["TIPO_REQ"] = (
        df["TIPO_REQ"]
        .astype(str)
        .str.strip()
        .str.upper()
        .map(MAPEAMENTO_TIPOS)
        .fillna(df["TIPO_REQ"])
    )

    if tipo_filtro != "TODOS":
        df = df[df["TIPO_REQ"] == tipo_filtro].copy()

    total_erro = len(df)

    m1, m2, m3 = st.columns(3)
    with m1:
        st.metric("Quantidade com Status ERRO", total_erro)
    with m2:
        st.metric("Status Destino Selecionado", f"{status_destino_label} ({codigo_destino})")
    with m3:
        st.metric("Período", f"{int(mes):02d}/{int(ano)}" if filtrar_periodo else "Todos")

    if total_erro == 0:
        st.info("Nenhum registro restante após aplicar o filtro de Tipo Requisição.")
        return

    chave_selecao = f"siafe_sel_ids_{int(ano)}_{int(mes)}_{filtrar_periodo}_{tipo_filtro}"
    if chave_selecao not in st.session_state:
        st.session_state[chave_selecao] = set()

    col_sel_all, col_clear_all, col_info_sel = st.columns([1.0, 1.0, 3.0])
    with col_sel_all:
        if st.button("☑️ Marcar todos", key="btn_marcar_todos_siafe"):
            st.session_state[chave_selecao] = {int(x) for x in df["ID_EVENTO"].dropna()}
            st.rerun()

    with col_clear_all:
        if st.button("⬜ Desmarcar todos", key="btn_desmarcar_todos_siafe"):
            st.session_state[chave_selecao] = set()
            st.rerun()

    df_grid = df.copy()
    df_grid.insert(0, "EXECUTAR", False)
    df_grid["STATUS_ATUAL"] = "ERRO (E)"
    df_grid["STATUS_DESTINO"] = f"{status_destino_label} ({codigo_destino})"
    df_grid["LINK_ALTERAR"] = df_grid["ID_EVENTO"].apply(
        lambda x: BASE_URL_SIAPE.format(id_evento=str(int(x))) if pd.notna(x) else None
    )
    df_grid["EXECUTAR"] = df_grid["ID_EVENTO"].apply(
        lambda x: int(x) in st.session_state[chave_selecao] if pd.notna(x) else False
    )

    colunas_grid = [
        "EXECUTAR",
        "ID_EVENTO",
        "STATUS_ATUAL",
        "STATUS_DESTINO",
        "TIPO_REQ",
        "CHAVE_FOLHA",
        "RECIBO",
        "ANO",
        "MES",
        "MOTIVO_ERRO",
        "LINK_ALTERAR",
    ]

    df_editado = st.data_editor(
        df_grid[colunas_grid],
        width="stretch",
        hide_index=True,
        key=f"editor_siafe_{chave_selecao}",
        disabled=[c for c in colunas_grid if c != "EXECUTAR"],
        column_config={
            "EXECUTAR": st.column_config.CheckboxColumn("EXECUTAR", default=False),
            "ID_EVENTO": st.column_config.NumberColumn("ID EVENTO", format="%d"),
            "STATUS_ATUAL": st.column_config.TextColumn("STATUS ATUAL"),
            "STATUS_DESTINO": st.column_config.TextColumn("STATUS DESTINO"),
            "TIPO_REQ": st.column_config.TextColumn("TIPO REQUISIÇÃO"),
            "CHAVE_FOLHA": st.column_config.TextColumn("CHAVE FOLHA"),
            "RECIBO": st.column_config.TextColumn("RECIBO"),
            "ANO": st.column_config.NumberColumn("ANO", format="%d"),
            "MES": st.column_config.NumberColumn("MÊS", format="%d"),
            "MOTIVO_ERRO": st.column_config.TextColumn("MOTIVO DO ERRO"),
            "LINK_ALTERAR": st.column_config.LinkColumn(
                "LINK SIAPE",
                display_text=r"evento-transmissao/(\d+)/alterar",
            ),
        },
    )

    ids_marcados = [
        int(row["ID_EVENTO"])
        for _, row in df_editado.iterrows()
        if bool(row["EXECUTAR"]) and pd.notna(row["ID_EVENTO"])
    ]
    st.session_state[chave_selecao] = set(ids_marcados)

    with col_info_sel:
        st.caption(f"**{len(ids_marcados)}** registro(s) marcado(s) para execução.")

    # ==========================================================================
    # EXECUÇÃO EM LOTE / FILA DOS MARCADOS
    # ==========================================================================
    st.divider()
    st.subheader(f"🚀 Fila de Execução ({len(ids_marcados)} selecionado(s))")

    if not ids_marcados:
        st.info("Marque **1 ou mais registros** na coluna **EXECUTAR** acima para montar a fila.")
        return

    df_fila = df_editado[df_editado["ID_EVENTO"].isin(ids_marcados)].copy()
    fila = [
        {
            "id_evento": int(r["ID_EVENTO"]),
            "status_destino": status_destino_label,
            "codigo_destino": codigo_destino,
            "tipo_req": str(r["TIPO_REQ"]),
            "recibo": str(r["RECIBO"]),
            "url": BASE_URL_SIAPE.format(id_evento=int(r["ID_EVENTO"])),
        }
        for _, r in df_fila.iterrows()
    ]
    urls_fila = [item["url"] for item in fila]

    tab1, tab2, tab3 = st.tabs([
        "Opção 1: Lote + Userscript v1.4",
        "Opção 2: Playwright Local (Fila Completa)",
        "Opção 3: Lista / JSON / CSV",
    ])

    with tab1:
        c_lote, c_delay, c_fechar = st.columns([1.2, 1.2, 1.6])
        with c_lote:
            tamanho_lote = st.number_input("Abas por onda", min_value=1, max_value=20, value=3, key="num_lote_siafe")
        with c_delay:
            intervalo_seg = st.number_input("Intervalo (s)", min_value=2.0, max_value=60.0, value=6.0, step=1.0, key="num_delay_siafe")
        with c_fechar:
            fechar_aba = st.checkbox("Fechar aba após confirmar", value=True, key="chk_fechar_aba_op1")

        _render_disparador_lote(urls_fila, int(tamanho_lote), float(intervalo_seg))

        script_op1 = _gerar_userscript_opcao1(status_destino_label, fechar_aba=fechar_aba)
        st.download_button(
            "⬇️ Baixar siape_opcao1_v1.4.user.js",
            data=script_op1.encode("utf-8"),
            file_name="siape_opcao1_v1.4.user.js",
            mime="application/javascript",
            key="dl_op1",
        )
        with st.expander("Ver Userscript v1.4"):
            st.code(script_op1, language="javascript")

    with tab2:
        script_op2 = _gerar_script_playwright_opcao2(fila)
        st.download_button(
            "⬇️ Baixar fila_opcao2_playwright.py",
            data=script_op2.encode("utf-8"),
            file_name="fila_opcao2_playwright.py",
            mime="text/x-python",
            key="dl_op2",
        )
        st.code(script_op2, language="python")

    with tab3:
        txt_urls = "\n".join(urls_fila)
        json_op3 = json.dumps(fila, indent=2, ensure_ascii=False)
        csv_op3 = pd.DataFrame(fila).to_csv(index=False)

        c_j, c_c = st.columns(2)
        with c_j:
            st.download_button(
                "⬇️ Baixar fila.json",
                data=json_op3.encode("utf-8"),
                file_name="fila_siafe.json",
                mime="application/json",
                key="dl_op3_json",
            )
        with c_c:
            st.download_button(
                "⬇️ Baixar fila.csv",
                data=csv_op3.encode("utf-8"),
                file_name="fila_siafe.csv",
                mime="text/csv",
                key="dl_op3_csv",
            )
        st.text_area("URLs para copiar (1 por linha)", value=txt_urls, height=140, key="txt_urls_fila")
        st.code(json_op3, language="json")

