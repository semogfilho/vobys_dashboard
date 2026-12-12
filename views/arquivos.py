# -*- coding: utf-8 -*-
import streamlit as st
import pandas as pd
import os
import re
from datetime import datetime


def _condicao_periodo_sql(ano_selecionado, mes_chave, alias="si"):
    ano_int = int(ano_selecionado)
    mes_int = int(mes_chave)
    prefixo_col = f"{alias}." if alias else ""
    if mes_int == 13:
        return (
            f"{prefixo_col}ano = {ano_int} AND ("
            f"({prefixo_col}mes = 12 AND ("
            f"UPPER(NVL({prefixo_col}chave_folha, '')) LIKE '%13/%' "
            f"OR UPPER(NVL({prefixo_col}chave_folha, '')) LIKE '%13-%' "
            f"OR UPPER(NVL({prefixo_col}chave_folha, '')) LIKE '%GRAT%' "
            f"OR UPPER(NVL({prefixo_col}chave_folha, '')) LIKE '%DECIMO%'"
            f")) OR {prefixo_col}mes = 13)"
        )
    return f"{prefixo_col}ano = {ano_int} AND {prefixo_col}mes = {mes_int}"


def render(conn, ano_selecionado, mes_chave, meses_disponiveis):
    # --- CSS AVANÇADO PARA PADRONIZAÇÃO DO LAYOUT ---
    st.markdown("""
        <style>
            .block-container {
                padding-top: 1rem !important;
                padding-bottom: 1rem !important;
            }
            div[data-testid="stVerticalBlock"] > div:first-child {
                margin-top: 0px !important;
                padding-top: 0px !important;
            }
            div[data-testid="stMetric"] {
                background-color: #f8f9fa;
                padding: 10px 15px !important;
                border-radius: 8px !important;
                border: 1px solid #e9ecef !important;
            }
        </style>
    """, unsafe_allow_html=True)

    titulo_limpo = "Auditoria de Integração - Batimento Bidirecional"
    st.title(f".. {titulo_limpo}")

    competencia_texto = f"{meses_disponiveis[mes_chave]}/{ano_selecionado}"
    st.markdown(f"**Validação cruzada (Base Lógica ⇄ Armazenamento Físico) dos layouts para {competencia_texto}.**")
    st.markdown("---")

    cursor = conn.cursor()
    where_sql = _condicao_periodo_sql(ano_selecionado, mes_chave, alias="si")
    comp_arq = f"{int(ano_selecionado)}{int(mes_chave):02d}"

    sql_estrategico = f"""
        SELECT
            ID_SIAFE_EVENTO_INTEGRACAO,
            e.SIGLA,
            TRIM(ind_tipo_requisicao) AS TIPO,
            TRIM(codigo_sefaz) AS SEFAZ,
            SUBSTR(TRIM(tipo_folha_sefaz), 2, 1) AS TIPO_FOLHA,
            TRIM(tipo_arquivo) AS TIPO_ARQ,
            TRIM(codigo_relatorio) AS RELATORIO
        FROM sw_publico.SIAFE_EVENTO_INTEGRACAO si
        join sw_publico.empresa e on si.id_empresa=e.id_empresa
        WHERE {where_sql}
    """

    with st.spinner("Realizando batimento bidirecional..."):
        try:
            cursor.execute(sql_estrategico)
            rows = cursor.fetchall()

            # --- 1. PROCESSAMENTO: BANCO -> FÍSICO ---
            banco_contagem = {'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0}
            banco_para_ftp_encontrados = {'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0}

            set_arquivos_banco = set()
            arquivos_faltantes_no_ftp = []

            for id_reg, id_sigla, tipo, sefaz, tipo_folha, tipo_arq, relatorio in rows:
                if not tipo:
                    continue
                tipo_limpo = str(tipo).strip().upper()

                if tipo_limpo in banco_contagem:
                    banco_contagem[tipo_limpo] += 1

                    if tipo_limpo == 'V1':
                        pasta, prefixo = '/home/vobys/ftp/data/SIAPE-COLABORADORES/', 'FP_COL_'
                    elif tipo_limpo == 'V2':
                        pasta, prefixo = '/home/vobys/ftp/data/SIAPE-CREDITOS/', 'FP_CRE_'
                    else:
                        pasta, prefixo = '/home/vobys/ftp/data/SIAPE-FOLHAS/', 'FP_'

                    nome_base = f"{tipo_folha}_{comp_arq}_{tipo_arq}_{relatorio}.csv"

                    caminho_principal = os.path.join(pasta, f"{prefixo}{sefaz}_{nome_base}")
                    sefaz_lpad = str(sefaz).zfill(3)
                    caminho_alternativo = os.path.join(pasta, f"{prefixo}{sefaz_lpad}_{nome_base}")

                    nome_arq_principal = f"{prefixo}{sefaz}_{nome_base}"
                    nome_arq_alternativo = f"{prefixo}{sefaz_lpad}_{nome_base}"

                    if os.path.exists(caminho_principal):
                        banco_para_ftp_encontrados[tipo_limpo] += 1
                        set_arquivos_banco.add(nome_arq_principal)
                    elif os.path.exists(caminho_alternativo):
                        banco_para_ftp_encontrados[tipo_limpo] += 1
                        set_arquivos_banco.add(nome_arq_alternativo)
                    else:
                        categoria_desc = (
                            "SIAPE-COLABORADORES (V1)" if tipo_limpo == 'V1'
                            else ("SIAPE-CREDITOS (V2)" if tipo_limpo == 'V2'
                            else ("SIAPE-FOLHA_ORCAMENTARIO (V3)" if tipo_limpo == 'V3'
                            else "SIAPE_FOLHA_PATRONAL (V4)"))
                        )
                        arquivos_faltantes_no_ftp.append({
                            "ID_SIAPE": id_reg,
                            "SIGLA": id_sigla,
                            "CATEGORIA": categoria_desc,
                            "ARQUIVO_ESPERADO": nome_arq_alternativo,
                            "STATUS": "Pendente de Geração Física"
                        })

            # --- 2. PROCESSAMENTO REVERSO: FÍSICO -> BANCO (COM DETECÇÃO DE DUPLICIDADE) ---
            pastas_alvo = [
                ('/home/vobys/ftp/data/SIAPE-COLABORADORES/', 'V1'),
                ('/home/vobys/ftp/data/SIAPE-CREDITOS/', 'V2'),
                ('/home/vobys/ftp/data/SIAPE-FOLHAS/', 'V3_V4')
            ]

            total_arquivos_fisicos_pasta = {'V1': 0, 'V2': 0, 'V3': 0, 'V4': 0}
            arquivos_orfaos_no_banco = []
            arquivos_em_duplicidade = []
            rastreio_arquivos_vistos = {}

            for pasta, tipo_escopo in pastas_alvo:
                if os.path.exists(pasta):
                    for arquivo in os.listdir(pasta):
                        if arquivo.endswith('.csv') and comp_arq in arquivo:
                            caminho_completo = os.path.join(pasta, arquivo)

                            # Identifica categoria do arquivo físico e soma na pasta
                            if 'FP_COL_' in arquivo:
                                nome_categoria = "SIAPE-COLABORADORES (V1)"
                                total_arquivos_fisicos_pasta['V1'] += 1
                            elif 'FP_CRE_' in arquivo:
                                nome_categoria = "SIAPE-CREDITOS (V2)"
                                total_arquivos_fisicos_pasta['V2'] += 1
                            else:
                                if re.search(r'_[89]_', arquivo):
                                    nome_categoria = "SIAPE_FOLHA_PATRONAL (V4)"
                                    total_arquivos_fisicos_pasta['V4'] += 1
                                else:
                                    nome_categoria = "SIAPE-FOLHA_ORCAMENTARIO (V3)"
                                    total_arquivos_fisicos_pasta['V3'] += 1

                            # Controle de Duplicidade no Storage Físico
                            if arquivo in rastreio_arquivos_vistos:
                                timestamp_mod = os.path.getmtime(caminho_completo)
                                data_str = datetime.fromtimestamp(timestamp_mod).strftime('%d/%m/%Y %H:%M:%S')

                                arquivos_em_duplicidade.append({
                                    "CATEGORIA": nome_categoria,
                                    "ARQUIVO_DUPLICADO": arquivo,
                                    "ID_SIAFE_EVENTO_INTEGRACAO": "",
                                    "ID_FOLHA": "",
                                    "CHAVE_FOLHA": "",
                                    "TIPO_ARQUIVO": "",
                                    "DATA_MODIFICACAO": data_str,
                                    "CAMINHO_COMPLETO": caminho_completo,
                                    "STATUS": "Arquivo Físico Duplicado no Storage"
                                })
                            else:
                                rastreio_arquivos_vistos[arquivo] = caminho_completo

                            # Valida órfãos (não mapeados no banco)
                            if arquivo not in set_arquivos_banco:
                                timestamp_modificacao = os.path.getmtime(caminho_completo)
                                data_arquivo_str = datetime.fromtimestamp(timestamp_modificacao).strftime('%d/%m/%Y %H:%M:%S')

                                arquivos_orfaos_no_banco.append({
                                    "CATEGORIA": nome_categoria,
                                    "ARQUIVO_ENCONTRADO": arquivo,
                                    "DATA_MODIFICACAO": data_arquivo_str,
                                    "CAMINHO_COMPLETO": caminho_completo,
                                    "STATUS": "Não Mapeado nos Metadados"
                                })

            # --- 2.1. DETECÇÃO DE DUPLICIDADE LÓGICA (METADADOS/BANCO) ---
            where_dup_sql = _condicao_periodo_sql(ano_selecionado, mes_chave, alias="")
            sql_duplicidade_banco = f"""
                SELECT
                    LPAD(codigo_sefaz, 3, '0') AS codigo_sefaz,
                    tipo_arquivo,
                    codigo_relatorio,
                    ind_tipo_requisicao,
                    tipo_folha_sefaz,
                    LISTAGG(DISTINCT TO_CHAR(id_siafe_evento_integracao), ', ')
                        WITHIN GROUP (ORDER BY id_siafe_evento_integracao) AS ids_evento,
                    LISTAGG(DISTINCT NVL(TO_CHAR(id_folha), '-'), ', ')
                        WITHIN GROUP (ORDER BY NVL(TO_CHAR(id_folha), '-')) AS ids_folha,
                    LISTAGG(DISTINCT NVL(TRIM(chave_folha), '-'), ', ')
                        WITHIN GROUP (ORDER BY NVL(TRIM(chave_folha), '-')) AS chaves_folha,
                    LISTAGG(DISTINCT NVL(TRIM(tipo_arquivo), '-'), ', ')
                        WITHIN GROUP (ORDER BY NVL(TRIM(tipo_arquivo), '-')) AS tipos_arquivo,
                    count(0) AS qtde
                FROM sw_publico.SIAFE_EVENTO_INTEGRACAO
                WHERE {where_dup_sql}
                GROUP BY
                    LPAD(codigo_sefaz, 3, '0'),
                    tipo_arquivo,
                    codigo_relatorio,
                    ind_tipo_requisicao,
                    tipo_folha_sefaz
                HAVING count(0) > 1
            """
            cursor.execute(sql_duplicidade_banco)
            rows_dup_banco = cursor.fetchall()

            for (
                cod_sef, t_arq, cod_rel, ind_req, t_folha,
                ids_evento, ids_folha, chaves_folha, tipos_arquivo, qtde
            ) in rows_dup_banco:
                tipo_limpo = str(ind_req).strip().upper()
                if tipo_limpo == 'V1':
                    cat_desc = "SIAPE-COLABORADORES (V1)"
                elif tipo_limpo == 'V2':
                    cat_desc = "SIAPE-CREDITOS (V2)"
                elif tipo_limpo == 'V4':
                    cat_desc = "SIAPE_FOLHA_PATRONAL (V4)"
                else:
                    cat_desc = "SIAPE-FOLHA_ORCAMENTARIO (V3)"

                sub_t_folha = str(t_folha).strip()[1:2] if t_folha and len(str(t_folha).strip()) >= 2 else "X"
                prefixo_arq = "FP_COL_" if tipo_limpo == 'V1' else ("FP_CRE_" if tipo_limpo == 'V2' else "FP_")
                nome_arq_gerado = f"{prefixo_arq}{cod_sef}_{sub_t_folha}_{comp_arq}_{t_arq}_{cod_rel}.csv"

                if tipo_limpo == 'V1':
                    pasta_alvo_dup = '/home/vobys/ftp/data/SIAPE-COLABORADORES/'
                elif tipo_limpo == 'V2':
                    pasta_alvo_dup = '/home/vobys/ftp/data/SIAPE-CREDITOS/'
                else:
                    pasta_alvo_dup = '/home/vobys/ftp/data/SIAPE-FOLHAS/'

                caminho_absoluto_dup = os.path.join(pasta_alvo_dup, nome_arq_gerado)
                if os.path.exists(caminho_absoluto_dup):
                    ts_mod = os.path.getmtime(caminho_absoluto_dup)
                    data_mod_str = datetime.fromtimestamp(ts_mod).strftime('%d/%m/%Y %H:%M:%S')
                else:
                    data_mod_str = "N/A (Múltiplos registros BD)"

                arquivos_em_duplicidade.append({
                    "CATEGORIA": cat_desc,
                    "ARQUIVO_DUPLICADO": nome_arq_gerado,
                    "ID_SIAFE_EVENTO_INTEGRACAO": ids_evento or "",
                    "ID_FOLHA": ids_folha or "",
                    "CHAVE_FOLHA": chaves_folha or "",
                    "TIPO_ARQUIVO": tipos_arquivo or (str(t_arq).strip() if t_arq is not None else ""),
                    "DATA_MODIFICACAO": data_mod_str,
                    "CAMINHO_COMPLETO": caminho_absoluto_dup,
                    "STATUS": f"Registro Duplicado na Base de Dados (Qtd: {qtde})"
                })

            # --- 3. MONTAGEM E ESTILIZAÇÃO DO PAINEL ---
            batimento_dados = [
                {"CATEGORIA": "SIAPE_FOLHA_PATRONAL (V4)", "QTD_METADADOS": banco_contagem['V4'], "CONFIRMADOS_OK": banco_para_ftp_encontrados['V4'], "QTD_STORAGE_REAL": total_arquivos_fisicos_pasta['V4']},
                {"CATEGORIA": "SIAPE-FOLHA_ORCAMENTARIO (V3)", "QTD_METADADOS": banco_contagem['V3'], "CONFIRMADOS_OK": banco_para_ftp_encontrados['V3'], "QTD_STORAGE_REAL": total_arquivos_fisicos_pasta['V3']},
                {"CATEGORIA": "SIAPE-COLABORADORES (V1)", "QTD_METADADOS": banco_contagem['V1'], "CONFIRMADOS_OK": banco_para_ftp_encontrados['V1'], "QTD_STORAGE_REAL": total_arquivos_fisicos_pasta['V1']},
                {"CATEGORIA": "SIAPE-CREDITOS (V2)", "QTD_METADADOS": banco_contagem['V2'], "CONFIRMADOS_OK": banco_para_ftp_encontrados['V2'], "QTD_STORAGE_REAL": total_arquivos_fisicos_pasta['V2']}
            ]

            df_batimento = pd.DataFrame(batimento_dados)

            total_banco_geral = sum(banco_contagem.values())
            total_arquivos_confirmados = sum(banco_para_ftp_encontrados.values())
            total_orfaos = len(arquivos_orfaos_no_banco)
            total_faltantes = len(arquivos_faltantes_no_ftp)
            total_duplicados = len(arquivos_em_duplicidade)

            # --- CARDS DE PERFORMANCE ---
            c1, c2, c3, c4, c5 = st.columns(5)
            with c1:
                st.metric(label="Mapeados (Metadados)", value=f"{total_banco_geral}")
            with c2:
                st.metric(label="Confirmados no Storage", value=f"{total_arquivos_confirmados}", delta=f"{total_arquivos_confirmados} integrados")
            with c3:
                st.metric(
                    label="Pendências de Arquivo",
                    value=f"{total_faltantes}",
                    delta=f"{total_faltantes} ausentes" if total_faltantes > 0 else "OK",
                    delta_color="inverse" if total_faltantes > 0 else "normal"
                )
            with c4:
                st.metric(
                    label="Arquivos não Mapeados",
                    value=f"{total_orfaos}",
                    delta=f"{total_orfaos} órfãos" if total_orfaos > 0 else "Limpo",
                    delta_color="inverse" if total_orfaos > 0 else "normal"
                )
            with c5:
                st.metric(
                    label="Em Duplicidade",
                    value=f"{total_duplicados}",
                    delta=f"{total_duplicados} dup" if total_duplicados > 0 else "Nenhuma",
                    delta_color="inverse" if total_duplicados > 0 else "normal"
                )

            st.markdown("<br>", unsafe_allow_html=True)

            # --- ABAS DE ANÁLISE CORPORATIVA ---
            aba1, aba2, aba3, aba4 = st.tabs([
                "📊 Visão Geral do Batimento",
                "📁 Arquivos Pendentes no Storage",
                "⚠️ Arquivos Sem Vínculo de Integração",
                "🔄 Arquivos em Duplicidade"
            ])

            with aba1:
                st.markdown("### Resumo Estatístico de Coerência")

                def aplicar_cores_resumo(row):
                    banco = row['QTD_METADADOS']
                    ok = row['CONFIRMADOS_OK']
                    fisico = row['QTD_STORAGE_REAL']
                    if ok < banco:
                        return ['background-color: #fff5f5; color: #c92a2a; font-weight: bold;'] * len(row)
                    elif fisico > ok:
                        return ['background-color: #fff9db; color: #f59f00; font-weight: normal;'] * len(row)
                    else:
                        return ['background-color: #f4fbf7; color: #2b8a3e; font-weight: normal;'] * len(row)

                df_estilizado = df_batimento.style.apply(aplicar_cores_resumo, axis=1)

                st.dataframe(
                    df_estilizado,
                    width='stretch',
                    hide_index=True,
                    column_config={
                        "CATEGORIA": st.column_config.TextColumn("LAYOUT ANALISADO"),
                        "QTD_METADADOS": st.column_config.NumberColumn("QTD REGISTRADA NOS METADADOS", format="%d"),
                        "CONFIRMADOS_OK": st.column_config.NumberColumn("CONFIRMADOS NO STORAGE", format="%d"),
                        "QTD_STORAGE_REAL": st.column_config.NumberColumn("TOTAL DE ARQUIVOS NA PASTA", format="%d")
                    }
                )

                st.markdown("""
                <div style='display: flex; gap: 15px; font-size: 12px; margin-top: 5px; color: #666;'>
                    <span>🟢 <span style='color:#2b8a3e; font-weight:bold;'>Verde</span>: Sincronia Integral</span>
                    <span>🟡 <span style='color:#f59f00; font-weight:bold;'>Amarelo</span>: Arquivos sobressalentes na pasta</span>
                    <span>🔴 <span style='color:#c92a2a; font-weight:bold;'>Vermelho</span>: Registros pendentes de arquivo físico</span>
                </div>
                """, unsafe_allow_html=True)

                if total_faltantes == 0 and total_orfaos == 0 and total_duplicados == 0:
                    st.success("🎉 **Auditoria Concluída:** Sincronia de 100% atingida entre o mapeamento lógico e os diretórios do Storage, sem sobreposições.")

            with aba2:
                st.markdown("### 🔍 Protocolos de Integração aguardando a chegada do arquivo correspondente")
                if arquivos_faltantes_no_ftp:
                    df_falta = pd.DataFrame(arquivos_faltantes_no_ftp)
                    st.dataframe(
                        df_falta,
                        width='stretch',
                        hide_index=True,
                        column_config={
                            "CATEGORIA": st.column_config.TextColumn("LAYOUT ALVO"),
                            "ARQUIVO_ESPERADO": st.column_config.TextColumn("NOME DO ARQUIVO AUSENTE"),
                            "STATUS": st.column_config.TextColumn("STATUS DA AUDITORIA")
                        }
                    )
                else:
                    st.success("✅ Todos os registros lógicos possuem seus respectivos arquivos validados.")

            with aba3:
                st.markdown("### 🏴‍☠️ Arquivos físicos encontrados no Storage sem vínculo nos registros de integração")
                if arquivos_orfaos_no_banco:
                    df_orfaos = pd.DataFrame(arquivos_orfaos_no_banco)
                    df_orfaos = df_orfaos.sort_values(by='CAMINHO_COMPLETO', ascending=True)

                    st.dataframe(
                        df_orfaos,
                        width='stretch',
                        hide_index=True,
                        column_config={
                            "CATEGORIA": st.column_config.TextColumn("DIRETÓRIO DA PASTA"),
                            "ARQUIVO_ENCONTRADO": st.column_config.TextColumn("NOME DO ARQUIVO FÍSICO"),
                            "DATA_MODIFICACAO": st.column_config.TextColumn("DATA DO ARQUIVO"),
                            "CAMINHO_COMPLETO": st.column_config.TextColumn("ENDEREÇO ABSOLUTO"),
                            "STATUS": st.column_config.TextColumn("STATUS DA AUDITORIA")
                        }
                    )
                else:
                    st.success("✅ Nenhum arquivo sobressalente. Estrutura do Storage totalmente limpa.")

            with aba4:
                st.markdown("### 🔄 Arquivos em Duplicidade / Causadores de Sobreposição")
                if arquivos_em_duplicidade:
                    df_duplicados = pd.DataFrame(arquivos_em_duplicidade)
                    df_duplicados = df_duplicados.sort_values(by='CAMINHO_COMPLETO', ascending=True)

                    st.dataframe(
                        df_duplicados,
                        width='stretch',
                        hide_index=True,
                        column_config={
                            "CATEGORIA": st.column_config.TextColumn("DIRETÓRIO DA PASTA"),
                            "ARQUIVO_DUPLICADO": st.column_config.TextColumn("NOME DO ARQUIVO"),
                            "ID_SIAFE_EVENTO_INTEGRACAO": st.column_config.TextColumn("ID EVENTO INTEGRAÇÃO"),
                            "ID_FOLHA": st.column_config.TextColumn("ID FOLHA"),
                            "CHAVE_FOLHA": st.column_config.TextColumn("CHAVE FOLHA"),
                            "TIPO_ARQUIVO": st.column_config.TextColumn("TIPO ARQUIVO"),
                            "DATA_MODIFICACAO": st.column_config.TextColumn("DATA DO ARQUIVO"),
                            "CAMINHO_COMPLETO": st.column_config.TextColumn("ENDEREÇO ABSOLUTO"),
                            "STATUS": st.column_config.TextColumn("STATUS DA AUDITORIA")
                        }
                    )
                else:
                    st.success("✅ Nenhum arquivo em duplicidade detectado nos diretórios do Storage para esta competência.")

        except Exception as e:
            st.error(f"Erro ao processar auditoria analítica: {e}")

    cursor.close()

