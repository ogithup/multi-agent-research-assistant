"use client";

import React, { createContext, useContext, useEffect, useSyncExternalStore } from "react";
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

// The saved choice lives in localStorage. useSyncExternalStore renders "tr" on the server
// and during hydration, then switches to the saved locale, so markup never mismatches.
const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function getSnapshot(): Locale {
  return window.localStorage.getItem(LOCALE_STORAGE_KEY) === "en" ? "en" : "tr";
}

function getServerSnapshot(): Locale {
  return "tr";
}

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const locale = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  function setLocale(next: Locale) {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, next);
    listeners.forEach((listener) => listener());
  }

  return (
    <I18nContext.Provider value={{ locale, setLocale, t: DICTIONARY[locale] }}>
      {children}
    </I18nContext.Provider>
  );
}

export function useI18n() {
  return useContext(I18nContext);
}
