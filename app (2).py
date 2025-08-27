
import streamlit as st
import pandas as pd
from datetime import datetime, timedelta
import io
import re

# ---- Utilities ----
def build_name_maps(objects_df):
    canonical = {}
    for nm in objects_df["object_name"].tolist():
        canonical[nm.casefold()] = nm
    return canonical

def normalize_object_name(user_text, name_map):
    if not isinstance(user_text, str) or not user_text.strip():
        return None, "Lütfen nesne adını girin."
    key = user_text.strip().casefold()
    if key in name_map:
        return name_map[key], None
    key2 = re.sub(r"\s+", " ", key)
    if key2 in name_map:
        return name_map[key2], None
    matches = [v for k, v in name_map.items() if key2 in k]
    if len(matches) == 1:
        return matches[0], None
    return None, "Nesne adı bulunamadı. Listeden bir ad yazın (ör. 'FİNAL ŞURUP TANKI 5', 'HAT 3', 'POM')."

def normalize_sanitization_type(txt):
    """Map user free text to canonical types:
    Canonical set: 'Durulama', '3 Adım Kostik', '3 Adım Sıcak Su', '5 Adım', '7 Adım'
    """
    if not isinstance(txt, str) or not txt.strip():
        return None, "Lütfen 'Durulama', '5 Adım', '7 Adım', '3 Adım Kostik' veya '3 Adım Sıcak Su' yazın."
    t = txt.strip().casefold()

    # Turkish i/ı tolerant simple replacements
    t = t.replace("sıcak", "sicak")

    # Direct keywords
    if "durulama" in t or "rinse" in t:
        return "Durulama", None
    if ("3" in t and "kost" in t) or "kostik" in t:
        return "3 Adım Kostik", None
    if ("3" in t and "sicak" in t) or "sicak su" in t:
        return "3 Adım Sıcak Su", None
    if "5" in t:
        return "5 Adım", None
    if "7" in t:
        return "7 Adım", None

    return None, "Geçersiz tip. 'Durulama', '5 Adım', '7 Adım', '3 Adım Kostik' veya '3 Adım Sıcak Su' yazın."

def parse_ddmmyy(txt):
    if not isinstance(txt, str):
        return None, "Tarih metin olmalı."
    s = txt.strip()
    if not re.fullmatch(r"\d{2}/\d{2}/(\d{2}|\d{4})", s):
        return None, "Tarihi 'DD/MM/YY' biçiminde sadece sayı ile girin (ör. 26/08/25)."
    from datetime import datetime
    for fmt in ("%d/%m/%y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date(), None
        except ValueError:
            continue
    return None, "Geçersiz tarih. Örn: 26/08/25 veya 26/08/2025"

st.set_page_config(page_title="Sanitasyon Takip Sistemi", layout="wide")

@st.cache_data
def load_data():
    objects = pd.read_csv("objects.csv")
    schedules = pd.read_csv("schedules.csv")
    try:
        logs = pd.read_csv("logs.csv", parse_dates=["date", "timestamp"])
    except Exception:
        logs = pd.DataFrame(columns=[
            "timestamp", "date", "object_id", "object_name", "sanitization_type",
            "performed_by", "notes"
        ])
    return objects, schedules, logs

def save_logs(df):
    df.to_csv("logs.csv", index=False)

def calc_last_done(logs, object_id, sanitization_type):
    mask = (logs["object_id"] == object_id) & (logs["sanitization_type"] == sanitization_type)
    subset = logs.loc[mask]
    if subset.empty:
        return None
    return pd.to_datetime(subset["date"]).max()

def make_due_table(objects, schedules, logs):
    rows = []
    today = datetime.now().date()
    for _, sch in schedules.iterrows():
        oid = sch["object_id"]
        s_type = sch["sanitization_type"]
        freq = int(sch["frequency_days"])
        last_done = calc_last_done(logs, oid, s_type)
        if last_done is None:
            next_due = today  # henüz yapılmadıysa bugün due kabul
        else:
            next_due = (pd.to_datetime(last_done).date() + timedelta(days=freq))
        days_left = (next_due - today).days
        if days_left < 0:
            status = "GEÇ KALDI"
        elif days_left <= 2:
            status = "YAKLAŞIYOR"
        else:
            status = "UYGUN"
        rows.append({
            "object_id": oid,
            "Nesne": sch["object_name"],
            "Sanitasyon": s_type,
            "Periyot (gün)": freq,
            "Son Yapılma": None if last_done is None else pd.to_datetime(last_done).date(),
            "Bir Sonraki Termin": next_due,
            "Kalan Gün": days_left,
            "Durum": status
        })
    df = pd.DataFrame(rows).sort_values(by=["Durum", "Bir Sonraki Termin", "Nesne"])
    return df

def export_logs_csv(logs, start, end):
    mask = (logs["date"] >= pd.to_datetime(start)) & (logs["date"] <= pd.to_datetime(end))
    out = logs.loc[mask].sort_values("date")
    return out

st.title("🧼 Sanitasyon Takip Sistemi")

objects, schedules, logs = load_data()

tab1, tab2, tab3 = st.tabs(["📅 Plan & Terminler", "✍️ Kayıt Ekle", "📤 Rapor / Dışa Aktar"])

with tab1:
    st.subheader("Planlanan İşler ve Termin Durumu")
    due_df = make_due_table(objects, schedules, logs)

    # Filtreler
    col1, col2 = st.columns(2)
    with col1:
        nesne_filter = st.multiselect("Nesne Filtre", sorted(due_df["Nesne"].unique()))
    with col2:
        durum_filter = st.multiselect("Durum Filtre", ["GEÇ KALDI", "YAKLAŞIYOR", "UYGUN"])

    df_show = due_df.copy()
    if nesne_filter:
        df_show = df_show[df_show["Nesne"].isin(nesne_filter)]
    if durum_filter:
        df_show = df_show[df_show["Durum"].isin(durum_filter)]

    st.dataframe(df_show, use_container_width=True)

with tab2:
    st.subheader("Sanitasyon Kaydı Ekle")

    # Build name map once
    name_map = build_name_maps(objects)

    st.markdown("**Tarih formatı:** `DD/MM/YY`  *(ör. 26/08/25)*  — **sadece sayı** girin.")
    st.markdown("**Nesne adı:** Örn: `FİNAL ŞURUP TANKI 5`, `HAT 3`, `POM`. (Küçük/büyük harf fark etmez; sistem düzeltecek.)")
    st.markdown("**CIP tipi:** `Durulama`, `5 Adım`, `7 Adım`, `3 Adım Kostik` veya `3 Adım Sıcak Su` yazın. Kısa yazımlar (örn. `5 adım`) da kabul edilir, sistem otomatik düzeltir.")

    colA, colB = st.columns(2)
    with colA:
        date_txt = st.text_input("Tarih (DD/MM/YY)", placeholder="DD/MM/YY")
        obj_txt = st.text_input("Nesne adı (ör. FİNAL ŞURUP TANKI 5)")
    with colB:
        s_type_txt = st.text_input("CIP tipi (5 adım / 7 adım / 3 adım kostik)")
        performer = st.text_input("Yapan Operatör / Ekip (opsiyonel)", "")

    notes = st.text_area("Notlar (opsiyonel)", "")

    if st.button("Kaydı Ekle"):
        date_val, err_d = parse_ddmmyy(date_txt)
        canon_name, err_n = normalize_object_name(obj_txt, name_map)
        canon_type, err_t = normalize_sanitization_type(s_type_txt)

        errors = [e for e in [err_d, err_n, err_t] if e]
        if errors:
            for e in errors:
                st.error(e)
        else:
            oid = objects.loc[objects["object_name"] == canon_name, "object_id"].iloc[0]
            new_row = {
                "timestamp": datetime.now(),
                "date": pd.to_datetime(date_val),
                "object_id": oid,
                "object_name": canon_name,
                "sanitization_type": canon_type,
                "performed_by": performer,
                "notes": notes
            }
            logs = pd.concat([logs, pd.DataFrame([new_row])], ignore_index=True)
            save_logs(logs)
            st.success(f"Kayıt eklendi: {date_val.strftime('%d/%m/%Y')} | {canon_name} | {canon_type}")

    st.markdown("**Son 10 Kayıt**")
    if not logs.empty:
        st.dataframe(logs.sort_values("date", ascending=False).head(10), use_container_width=True)
    else:
        st.info("Henüz kayıt yok.")

with tab3:

    st.subheader("Rapor / Dışa Aktar / İçe Aktar")
    if logs.empty:
        st.info("Henüz kayıt yok.")
    else:
        c1, c2 = st.columns(2)
        with c1:
            start = st.date_input("Başlangıç", value=logs["date"].min().date())
        with c2:
            end = st.date_input("Bitiş", value=logs["date"].max().date())

        report = export_logs_csv(logs, start, end)
        st.dataframe(report, use_container_width=True)

        csv_bytes = report.to_csv(index=False).encode("utf-8")
        st.download_button("CSV indir", data=csv_bytes, file_name=f"sanitasyon_kayitlari_{start}_to_{end}.csv", mime="text/csv")

        # Excel de sunalım
        xls_buf = io.BytesIO()
        with pd.ExcelWriter(xls_buf, engine="xlsxwriter") as writer:
            report.to_excel(writer, index=False, sheet_name="Kayıtlar")
        st.download_button("Excel indir (XLSX)", data=xls_buf.getvalue(), file_name=f"sanitasyon_kayitlari_{start}_to_{end}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    st.divider()
    st.markdown("### CSV ile Toplu İçe Aktar (Backfill)")
    st.caption("Beklenen sütunlar: date (YYYY-MM-DD), object_name, sanitization_type, performed_by (opsiyonel), notes (opsiyonel)")
    uploaded = st.file_uploader("CSV yükle", type=["csv"])
    if uploaded is not None:
        try:
            df_new = pd.read_csv(uploaded)
            required_cols = {"date", "object_name", "sanitization_type"}
            if not required_cols.issubset(set(df_new.columns)):
                st.error(f"Gerekli sütunlar eksik: {sorted(list(required_cols - set(df_new.columns)))}")
            else:
                # Map object_name -> object_id
                df_new["object_id"] = df_new["object_name"].map(dict(zip(objects["object_name"], objects["object_id"])))
                if df_new["object_id"].isna().any():
                    missing = df_new[df_new["object_id"].isna()]["object_name"].unique().tolist()
                    st.error(f"objects.csv içinde bulunamayan nesneler: {missing}")
                else:
                    df_new["timestamp"] = datetime.now()
                    if "performed_by" not in df_new.columns: df_new["performed_by"] = ""
                    if "notes" not in df_new.columns: df_new["notes"] = ""
                    df_new["date"] = pd.to_datetime(df_new["date"])
                    logs_combined = pd.concat([logs, df_new[["timestamp","date","object_id","object_name","sanitization_type","performed_by","notes"]]], ignore_index=True)
                    save_logs(logs_combined)
                    st.success(f"{len(df_new)} kayıt eklendi.")
        except Exception as e:
            st.error(f"İçe aktarım hata: {e}")


st.markdown("---")
st.caption("Not: Uygulama klasöründe objects.csv, schedules.csv ve logs.csv dosyaları ile çalışır. Kurallar için schedules.csv düzenlenebilir.")
