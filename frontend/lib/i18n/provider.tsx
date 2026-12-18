"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import { DICTIONARY, Locale } from "./dictionary";

const LOCALE_STORAGE_KEY = "mara_locale";

interface I18nContextValue {
  locale: Locale;
  setLocale: (next: Locale) => void;
  t: (typeof DICTIONARY)["tr"];
}

const I18nContext = createContext<I18nContextValue>({
  locale: "tr",
  setLocale: () => {},
  t: DICTIONARY.tr,
});

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<Locale>(() => {
    if (typeof window === "undefined") return "tr";
    const saved = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    return saved === "en" ? "en" : "tr";
  });

  useEffect(() => {
    if (typeof document !== "undefined") {
      document.documentElement.lang = locale;
    }
  }, [locale]);

  function setLocale(next: Locale) {
    setLocaleState(next);
    if (typeof window !== "undefined") {
      window.localStorage.setItem(LOCALE_STORAGE_KEY, next);
    }
  }

  return (
    <I18nContext.Provider
      value={{ locale, setLocale, t: DICTIONARY[locale] }}
    >
      {children}
    </I18nContext.Provider>
  );
}

export function useI18n() {
  return useContext(I18nContext);
}
