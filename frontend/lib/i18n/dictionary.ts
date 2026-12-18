export type Locale = "tr" | "en";

export const DICTIONARY: Record<
  Locale,
  {
    appName: string;
    login: string;
    register: string;
    settings: string;
    history: string;
    exportMd: string;
    exportPdf: string;
    skipToContent: string;
  }
> = {
  tr: {
    appName: "Çok Ajanlı Araştırma Asistanı",
    login: "Giriş Yap",
    register: "Kayıt Ol",
    settings: "Ayarlar",
    history: "Geçmiş",
    exportMd: "Markdown İndir",
    exportPdf: "PDF Dışa Aktar",
    skipToContent: "İçeriğe atla",
  },
  en: {
    appName: "Multi-Agent Research Assistant",
    login: "Sign In",
    register: "Sign Up",
    settings: "Settings",
    history: "History",
    exportMd: "Download Markdown",
    exportPdf: "Export PDF",
    skipToContent: "Skip to content",
  },
};
