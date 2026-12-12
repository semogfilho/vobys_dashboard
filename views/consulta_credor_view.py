# -*- coding: utf-8 -*-
import streamlit as st
import pandas as pd
import re
from datetime import datetime

import sefaz_client


def _fmt_valor(valor, padrao="N/D"):
    """Formata valores da API evitando exibição literal de 'None', 'null' ou vazio."""
    if valor is None:
        return padrao
    texto = str(valor).strip()
    if texto == "" or texto.lower() in ("none", "null", "nan"):
        return padrao
    return texto


def _fmt_booleano(valor, padrao="N/D"):
    """Formata campos booleanos da API para leitura amigável em PT-BR."""
    if valor is None:
        return padrao
    if isinstance(valor, bool):
        return "Sim" if valor else "Não"
    texto = str(valor).strip().lower()
    if texto in ("true", "sim", "s", "1", "y", "yes"):
        return "Sim"
    if texto in ("false", "não", "nao", "n", "0"):
        return "Não"
    return _fmt_valor(valor, padrao)


def _fmt_data(valor, padrao="N/D"):
    """Formata datas ISO (YYYY-MM-DD ou datetime) para DD/MM/YYYY quando possível."""
    texto = _fmt_valor(valor, padrao="")
    if not texto:
        return padrao
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y"):
        try:
            dt = datetime.strptime(texto[:19], fmt)
            return dt.strftime("%d/%m/%Y")
        except ValueError:
            continue
    return texto


def _card_html(label, value, value_style=""):
    """Gera o HTML padronizado do card de informação."""
    return (
        f'<div class="info-card">'
        f'<span class="info-label">{label}:</span>'
        f'<span class="info-value" style="{value_style}">{value}</span>'
        f'</div>'
    )


def consultar_credor_sefaz(ano, cpf_ou_credor):
    identificador_limpo = re.sub(r'\D', '', cpf_ou_credor)
    endpoint = f"apoio-geral/credor/{ano}/{identificador_limpo}"
    return sefaz_client.requisitar_sefaz("GET", endpoint)


def renderizar_consulta_credor(ano, mes):
    # CSS para alinhar rótulo e valor na mesma linha, ambos à esquerda com os dois pontos
    st.markdown("""
        <style>
            .info-card {
                background-color: #ffffff;
                border: 1px solid #e2e8f0;
                border-radius: 6px;
                padding: 8px 12px;
                margin-bottom: 6px;
                box-shadow: 0 1px 2px 0 rgba(0, 0, 0, 0.05);
                display: flex;
                justify-content: flex-start;
                align-items: center;
            }
            .info-label {
                font-size: 11px;
                font-weight: 600;
                color: #64748b;
                text-transform: uppercase;
                margin-right: 8px;
                white-space: nowrap;
            }
            .info-value {
                font-size: 13px;
                font-weight: 500;
                color: #1e293b;
                word-break: break-word;
            }
        </style>
    """, unsafe_allow_html=True)

    st.subheader(f"🔍 Consulta de Credor na SEFAZ (Exercício: {ano})")

    # --- LINHA DE BUSCA COMPACTA ---
    col_input, col_btn, col_vazio = st.columns([3, 1, 3])
    with col_input:
        cpf_input = st.text_input(
            "Informe o CPF ou Código do Credor:",
            max_chars=20,
            label_visibility="collapsed",
            placeholder="Digite o CPF ou Código..."
        )
    with col_btn:
        btn_consultar = st.button("Consultar", type="primary", use_container_width=True)

    # Executa a busca se o botão for acionado
    if btn_consultar:
        if not cpf_input.strip():
            st.warning("Por favor, informe um CPF ou código válido.")
            return

        with st.spinner(f"Buscando dados do credor para o exercício {ano}..."):
            resultado = consultar_credor_sefaz(ano, cpf_input.strip())
            st.session_state["resultado_credor_cache"] = resultado

    resultado = st.session_state.get("resultado_credor_cache")

    if resultado:
        # Verifica se o resultado veio com a estrutura de erro tratada pelo cliente
        if isinstance(resultado, dict) and resultado.get("erro"):
            perfil_usuario = st.session_state.get("perfil_usuario")
            if perfil_usuario in ['a', 'g']:
                st.error(f"⚠️ {resultado.get('mensagem')}")
            else:
                st.warning("⚠️ O serviço de consulta de credor está temporariamente indisponível. Por favor, contate o suporte técnico.")
        else:
            if isinstance(resultado, dict) and (
                resultado.get("codigo") or resultado.get("cpfCnpj") or resultado.get("nome") or resultado.get("cpf")
            ):
                # --- DADOS GERAIS DO CREDOR ---
                st.markdown("### 👤 Dados Gerais")

                status_geral = _fmt_valor(
                    resultado.get("status") or
                    resultado.get("situacao") or
                    resultado.get("flgAtivo") or
                    resultado.get("ativo"),
                    padrao="N/D"
                ).upper()

                codigo_credor = _fmt_valor(resultado.get("codigo"))
                tipo_credor = _fmt_valor(resultado.get("tipoCredor"))
                nome_credor = _fmt_valor(resultado.get("nome"))
                cpf_cnpj = _fmt_valor(resultado.get("cpf") or resultado.get("cpfCnpj"))
                pis_nit = _fmt_valor(resultado.get("pisPasepNIT") or resultado.get("numeroPisPasepNit"))

                nome_mun = _fmt_valor(resultado.get("nomeMunicipio"), padrao="")
                cod_mun = _fmt_valor(resultado.get("codigoMunicipio"), padrao="")
                uf = _fmt_valor(resultado.get("uf"), padrao="")
                municipio_base = nome_mun or cod_mun or "N/D"
                municipio_uf = f"{municipio_base} - {uf}" if uf else municipio_base

                data_cadastro = _fmt_data(resultado.get("dataCadastro"))
                data_atualizacao = _fmt_data(resultado.get("dataAtualizacaoCadastro"))
                internacional = _fmt_booleano(resultado.get("internacional"))

                # Linha 1: Identificação principal e Status
                c1, c2, c3, c4 = st.columns([3.8, 2.0, 1.6, 1.6])
                with c1:
                    st.markdown(_card_html("Nome do Credor", nome_credor), unsafe_allow_html=True)
                with c2:
                    st.markdown(_card_html("CPF / CNPJ", cpf_cnpj), unsafe_allow_html=True)
                with c3:
                    st.markdown(_card_html("Código", codigo_credor), unsafe_allow_html=True)
                with c4:
                    cor_status = "#16a34a" if status_geral == "ATIVO" else "#dc2626"
                    st.markdown(
                        _card_html("Status", status_geral, f"color: {cor_status}; font-weight: bold;"),
                        unsafe_allow_html=True
                    )

                # Linha 2: Tipo, PIS/NIT e Município/UF
                c5, c6, c7 = st.columns([1.8, 3.2, 4.0])
                with c5:
                    st.markdown(_card_html("Tipo", tipo_credor), unsafe_allow_html=True)
                with c6:
                    st.markdown(_card_html("PIS/PASEP/NIT", pis_nit), unsafe_allow_html=True)
                with c7:
                    st.markdown(_card_html("Município / UF", municipio_uf), unsafe_allow_html=True)

                # Linha 3: Datas do cadastro e Internacional
                c8, c9, c10 = st.columns([3.0, 3.6, 2.4])
                with c8:
                    st.markdown(_card_html("Data Cadastro", data_cadastro), unsafe_allow_html=True)
                with c9:
                    st.markdown(_card_html("Atualiz. Cadastro", data_atualizacao), unsafe_allow_html=True)
                with c10:
                    st.markdown(_card_html("Internacional", internacional), unsafe_allow_html=True)

                # --- ENDEREÇO E CONTATO ---
                with st.expander("📍 Endereço e Contatos", expanded=True):
                    endereco = _fmt_valor(resultado.get("endereco"))
                    bairro = _fmt_valor(resultado.get("bairro"))
                    cep = _fmt_valor(resultado.get("cep"))
                    telefone = _fmt_valor(resultado.get("telefone"))
                    telefone2 = _fmt_valor(resultado.get("telefone2"))
                    celular = _fmt_valor(resultado.get("telefoneCelular") or resultado.get("celular"))
                    email = _fmt_valor(resultado.get("email"))
                    cod_mun_exib = _fmt_valor(resultado.get("codigoMunicipio"))
                    data_ref_exib = _fmt_data(resultado.get("dataAtual"))

                    ec1, ec2 = st.columns([5.5, 3.5])
                    with ec1:
                        st.markdown(_card_html("Endereço", endereco), unsafe_allow_html=True)
                    with ec2:
                        st.markdown(_card_html("Bairro", bairro), unsafe_allow_html=True)

                    ec3, ec4, ec5 = st.columns([2.5, 4.0, 2.5])
                    with ec3:
                        st.markdown(_card_html("CEP", cep), unsafe_allow_html=True)
                    with ec4:
                        st.markdown(_card_html("Município / UF", municipio_uf), unsafe_allow_html=True)
                    with ec5:
                        st.markdown(_card_html("Cód. Município", cod_mun_exib), unsafe_allow_html=True)

                    cc1, cc2, cc3, cc4 = st.columns([2.0, 2.0, 2.0, 3.0])
                    with cc1:
                        st.markdown(_card_html("Telefone", telefone), unsafe_allow_html=True)
                    with cc2:
                        st.markdown(_card_html("Telefone 2", telefone2), unsafe_allow_html=True)
                    with cc3:
                        st.markdown(_card_html("Celular", celular), unsafe_allow_html=True)
                    with cc4:
                        st.markdown(_card_html("E-mail", email), unsafe_allow_html=True)

                    st.caption(f"Data de referência retornado pela SEFAZ: {data_ref_exib}")

                # --- DOMICÍLIOS BANCÁRIOS ---
                st.markdown("### 🏦 Domicílios Bancários")

                dados_bancarios = (
                    resultado.get("domiciliosBancario") or
                    resultado.get("domiciliosBancarios") or
                    resultado.get("dadosBancarios") or
                    resultado.get("contasBancarias") or
                    resultado.get("contaBancaria") or
                    resultado.get("bancos") or
                    []
                )

                if dados_bancarios and isinstance(dados_bancarios, list) and len(dados_bancarios) > 0:
                    df_bancos = pd.DataFrame(dados_bancarios)
                    df_bancos.columns = [str(c).upper() for c in df_bancos.columns]

                    st.dataframe(
                        df_bancos,
                        use_container_width=True,
                        hide_index=True,
                        column_config={
                            "NUMEROBANCO": st.column_config.TextColumn("Banco"),
                            "NUMEROAGENCIA": st.column_config.TextColumn("Agência"),
                            "DVAGENCIA": st.column_config.TextColumn("DV Agência"),
                            "NUMEROCONTA": st.column_config.TextColumn("Conta"),
                            "DIGITO": st.column_config.TextColumn("DV Conta"),
                            "STATUS": st.column_config.TextColumn("Status Conta"),
                            "MATRICULA": st.column_config.TextColumn("Matrícula"),
                            "CONTAPOUPANCA": st.column_config.TextColumn("Poupança?")
                        }
                    )
                else:
                    st.info("Nenhum domicílio bancário retornado para este credor.")

                # --- INSPETOR DE JSON COMPLETO (ATIVADO NOVAMENTE) ---
                with st.expander("📄 Inspecionar JSON Completo da API (Ver Todos os Campos)"):
                    st.json(resultado)

            elif isinstance(resultado, list) and len(resultado) > 0:
                st.success("Dados encontrados com sucesso!")
                df = pd.DataFrame(resultado)
                st.dataframe(df, use_container_width=True, hide_index=True)
            else:
                st.warning("⚠️ Nenhum registro encontrado para o identificador informado neste exercício.")


def render(conn, ano, mes, meses_lista=None):
    renderizar_consulta_credor(ano, mes)

