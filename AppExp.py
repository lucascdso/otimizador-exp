import streamlit as st
import pandas as pd
import numpy as np
from thefuzz import process

# --- Configurações da Página ---
st.set_page_config(page_title="Otimizador Logístico MKP", layout="wide")
st.title("📦 Otimizador Logístico - Expedição Marketplace")
st.markdown("""
Este aplicativo analisa a base de expedição, calcula o impacto ponderado de alterações nos prazos 
prometidos e recomenda ações (+/- dias) para atingir as metas de NS e Prazo.
""")

# --- Funções Auxiliares ---
def calcular_metricas_globais(df, col_ns, col_prazo):
    """Calcula NS e Prazo ponderados pela Qtd de Pedidos"""
    vol_total = df['Qtd Pedidos'].sum()
    if vol_total == 0:
        return 0.0, 0.0
    ns_global = np.average(df[col_ns], weights=df['Qtd Pedidos'])
    prazo_global = np.average(df[col_prazo], weights=df['Qtd Pedidos'])
    return ns_global, prazo_global

def buscar_seller_fuzzy(nome_busca, lista_sellers):
    """Encontra o nome do seller mais parecido com o digitado"""
    # Retorna o nome mais próximo caso a similaridade seja superior a 60%
    match, score = process.extractOne(nome_busca, lista_sellers)
    return match if score >= 60 else None

# --- Upload do Arquivo ---
uploaded_file = st.file_uploader("Suba a base analítica (CSV)", type=['csv'])

if uploaded_file:
    # Lendo o CSV
    df = pd.read_csv(uploaded_file)
    
    # Validação de colunas necessárias
    cols_necessarias = ['Seller', 'Qtd Pedidos', 'Prazo Prometido (Dias Úteis)', 'NS (Atual)', 
                        'NS (-3)', 'NS (-2)', 'NS (-1)', 'NS (+1)', 'NS (+2)', 'NS (+3)']
    
    if not all(col in df.columns for col in cols_necessarias):
        st.error(f"Erro: O arquivo deve conter as colunas: {', '.join(cols_necessarias)}")
    else:
        # --- CORREÇÃO DE DADOS (Evita o erro TypeError) ---
        for col in cols_necessarias:
            if col != 'Seller':
                # Se a coluna for lida como texto (object), substitui vírgula por ponto
                if df[col].dtype == object:
                    df[col] = df[col].astype(str).str.replace(',', '.')
                # Força conversão para número; o que for texto inválido vira NaN, preenchido com 0
                df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0)
        
        # Opcionalmente, garantir que Qtd Pedidos seja um número inteiro positivo
        df['Qtd Pedidos'] = df['Qtd Pedidos'].abs()
        # --------------------------------------------------

        # Métricas Iniciais
        ns_atual, prazo_atual = calcular_metricas_globais(df, 'NS (Atual)', 'Prazo Prometido (Dias Úteis)')
        vol_total = df['Qtd Pedidos'].sum()
        
        st.divider()
        col1, col2 = st.columns(2)
        with col1:
            st.metric("NS Global Atual (Ponderado)", f"{ns_atual*100:.2f}%")
        with col2:
            st.metric("Prazo Prometido Atual (Ponderado)", f"{prazo_atual:.2f} dias úteis")
            
        st.divider()
        
        # --- Entradas de Simulação ---
        st.subheader("🎯 Definição de Metas Globais")
        col_meta1, col_meta2 = st.columns(2)
        meta_ns = col_meta1.number_input("Meta de NS (%)", min_value=0.0, max_value=100.0, value=float(ns_atual*100), step=0.5) / 100
        meta_prazo = col_meta2.number_input("Meta de Prazo (Dias Úteis)", min_value=0.0, value=float(prazo_atual), step=0.5)
        
        st.subheader("🛠️ Regras Específicas por Seller")
        st.markdown("""
        Digite o nome do seller (mesmo com erros de digitação) e o prazo que deseja fixar. 
        **O motor não alterará os prazos destes parceiros na otimização.**
        """)
        
        # Input dinâmico de sellers (Fuzzy Matching)
        seller_input = st.text_area("Formato: Nome do Seller, Prazo Fixo (um por linha). Ex:\nCarrefour, 2.0\nFasti Shop, 1.5")
        regras_especificas = {}
        
        if seller_input:
            linhas = seller_input.strip().split('\n')
            lista_original_sellers = df['Seller'].dropna().unique().tolist()
            
            for linha in linhas:
                if ',' in linha:
                    nome, prazo_texto = linha.split(',', 1)
                    nome_match = buscar_seller_fuzzy(nome.strip(), lista_original_sellers)
                    if nome_match:
                        try:
                            # Trata vírgulas no input manual (ex: 1,5 -> 1.5)
                            prazo_val = float(prazo_texto.strip().replace(',', '.'))
                            regras_especificas[nome_match] = prazo_val
                        except ValueError:
                            st.warning(f"Valor de prazo inválido para {nome_match}.")
            
            if regras_especificas:
                st.success(f"✅ Sellers mapeados com sucesso: {', '.join([f'{k} ({v}d)' for k,v in regras_especificas.items()])}")

        # --- Motor de Otimização (Heurística) ---
        if st.button("🚀 Rodar Otimização", type="primary"):
            with st.spinner("A otimizar cenários..."):
                df_otimizado = df.copy()
                
                # Colunas de trabalho base
                df_otimizado['Cenário Recomendado'] = 'Atual'
                df_otimizado['Novo Prazo'] = df_otimizado['Prazo Prometido (Dias Úteis)']
                df_otimizado['Novo NS'] = df_otimizado['NS (Atual)']
                
                # 1. Aplicar regras específicas (travadas pelo usuário)
                for seller, prazo_fixo in regras_especificas.items():
                    idx = df_otimizado[df_otimizado['Seller'] == seller].index
                    if not idx.empty:
                        df_otimizado.loc[idx, 'Novo Prazo'] = prazo_fixo
                        
                        # Tenta estimar qual seria o NS neste novo prazo fixado pelo usuário
                        delta_prazo = prazo_fixo - df_otimizado.loc[idx, 'Prazo Prometido (Dias Úteis)'].values[0]
                        closest_scenario = max(-3, min(3, int(round(delta_prazo))))
                        cenario_str = 'Atual' if closest_scenario == 0 else (f"+{closest_scenario}" if closest_scenario > 0 else str(closest_scenario))
                        
                        col_cenario = f"NS ({cenario_str})" if cenario_str != 'Atual' else 'NS (Atual)'
                        df_otimizado.loc[idx, 'Novo NS'] = df_otimizado.loc[idx, col_cenario]
                        df_otimizado.loc[idx, 'Cenário Recomendado'] = f"Fixo Manual ({prazo_fixo}d)"
                
                # 2. Heurística para os demais sellers (buscando as metas globais)
                sellers_livres = df_otimizado[~df_otimizado['Seller'].isin(regras_especificas.keys())].index
                
                # Calcula a sensibilidade de alteração (Marginal Gain/Loss)
                df_otimizado['Ganho_NS_Mais1'] = df_otimizado['NS (+1)'] - df_otimizado['NS (Atual)']
                df_otimizado['Perda_NS_Menos1'] = df_otimizado['NS (Atual)'] - df_otimizado['NS (-1)']
                
                # Limites de segurança da simulação
                loop_limit = 1000
                iterations = 0
                
                while iterations < loop_limit:
                    ns_sim, prazo_sim = calcular_metricas_globais(df_otimizado, 'Novo NS', 'Novo Prazo')
                    
                    # Para se bater as duas metas ou se não houver sellers livres
                    if ns_sim >= meta_ns and prazo_sim <= meta_prazo:
                        break
                    if len(sellers_livres) == 0:
                        break
                        
                    if ns_sim < meta_ns:
                        # Objetivo: Aumentar NS. Estratégia: Aumentar prazo de quem traz maior impacto de NS por volume
                        candidatos = df_otimizado.loc[sellers_livres]
                        candidatos = candidatos[candidatos['Cenário Recomendado'].isin(['-3', '-2', '-1', 'Atual', '+1', '+2'])]
                        if candidatos.empty: break
                        
                        candidatos['Score'] = candidatos['Ganho_NS_Mais1'] * candidatos['Qtd Pedidos']
                        melhor_idx = candidatos['Score'].idxmax()
                        
                        cenario_atual = df_otimizado.loc[melhor_idx, 'Cenário Recomendado']
                        novo_val = 1 if cenario_atual == 'Atual' else int(cenario_atual) + 1
                        novo_str = 'Atual' if novo_val == 0 else (f"+{novo_val}" if novo_val > 0 else str(novo_val))
                        
                        df_otimizado.loc[melhor_idx, 'Cenário Recomendado'] = novo_str
                        df_otimizado.loc[melhor_idx, 'Novo Prazo'] += 1
                        df_otimizado.loc[melhor_idx, 'Novo NS'] = df_otimizado.loc[melhor_idx, f"NS ({novo_str})" if novo_str != 'Atual' else 'NS (Atual)']
                        
                    elif prazo_sim > meta_prazo:
                        # Objetivo: Reduzir Prazo. Estratégia: Reduzir prazo de quem causa a menor perda de NS possível
                        candidatos = df_otimizado.loc[sellers_livres]
                        candidatos = candidatos[candidatos['Cenário Recomendado'].isin(['-2', '-1', 'Atual', '+1', '+2', '+3'])]
                        if candidatos.empty: break
                        
                        candidatos['Score_Perda'] = candidatos['Perda_NS_Menos1'] * candidatos['Qtd Pedidos']
                        melhor_idx = candidatos['Score_Perda'].idxmin()
                        
                        cenario_atual = df_otimizado.loc[melhor_idx, 'Cenário Recomendado']
                        novo_val = -1 if cenario_atual == 'Atual' else (int(cenario_atual.replace('+','')) - 1)
                        novo_str = 'Atual' if novo_val == 0 else (f"+{novo_val}" if novo_val > 0 else str(novo_val))
                        
                        df_otimizado.loc[melhor_idx, 'Cenário Recomendado'] = novo_str
                        df_otimizado.loc[melhor_idx, 'Novo Prazo'] -= 1
                        df_otimizado.loc[melhor_idx, 'Novo NS'] = df_otimizado.loc[melhor_idx, f"NS ({novo_str})" if novo_str != 'Atual' else 'NS (Atual)']
                    
                    iterations += 1

                # --- Apresentação de Resultados ---
                st.subheader("📊 Resultados da Otimização")
                ns_final, prazo_final = calcular_metricas_globais(df_otimizado, 'Novo NS', 'Novo Prazo')
                
                res_col1, res_col2 = st.columns(2)
                res_col1.metric("Novo NS Global Estimado", f"{ns_final*100:.2f}%", f"{(ns_final - ns_atual)*100:.2f} p.p.")
                res_col2.metric("Novo Prazo Global Estimado", f"{prazo_final:.2f} dias", f"{prazo_final - prazo_atual:.2f} dias", delta_color="inverse")
                
                # --- Cálculo de Impacto por Seller no TODO ---
                # Impacto % de NS: (Delta NS do Seller) * (Peso do Seller no Todo) * 100
                df_otimizado['Impacto NS Todo (p.p)'] = ((df_otimizado['Novo NS'] - df_otimizado['NS (Atual)']) * (df_otimizado['Qtd Pedidos'] / vol_total)) * 100
                
                # Impacto Absoluto Prazo: (Delta Prazo do Seller) * (Peso do Seller no Todo)
                df_otimizado['Impacto Prazo Todo (Dias Abs)'] = (df_otimizado['Novo Prazo'] - df_otimizado['Prazo Prometido (Dias Úteis)']) * (df_otimizado['Qtd Pedidos'] / vol_total)
                
                # Selecionar as colunas cruciais para a exibição
                tabela_final = df_otimizado[['Seller', 'Qtd Pedidos', 'Prazo Prometido (Dias Úteis)', 'NS (Atual)', 
                                            'Cenário Recomendado', 'Novo Prazo', 'Novo NS', 
                                            'Impacto NS Todo (p.p)', 'Impacto Prazo Todo (Dias Abs)']].copy()
                
                # Ordenar por maior impacto de mudança (quem mais afetou o NS geral)
                tabela_final = tabela_final.sort_values(by='Impacto NS Todo (p.p)', ascending=False)
                
                # Formatação visual apenas para exibir na tela do Streamlit (preservando o CSV limpo para download)
                tabela_display = tabela_final.copy()
                tabela_display['NS (Atual)'] = (tabela_display['NS (Atual)'] * 100).round(2).astype(str) + '%'
                tabela_display['Novo NS'] = (tabela_display['Novo NS'] * 100).round(2).astype(str) + '%'
                tabela_display['Impacto NS Todo (p.p)'] = tabela_display['Impacto NS Todo (p.p)'].round(4)
                tabela_display['Impacto Prazo Todo (Dias Abs)'] = tabela_display['Impacto Prazo Todo (Dias Abs)'].round(4)
                
                st.dataframe(tabela_display, use_container_width=True)
                
                # Botão de Exportação de CSV
                csv_export = tabela_final.to_csv(index=False).encode('utf-8')
                st.download_button(
                    label="📥 Baixar Tabela de Ações Recomendadas (CSV)",
                    data=csv_export,
                    file_name='resultado_otimizacao_logistica.csv',
                    mime='text/csv',
                )
