import { useEffect, useState } from "react";

export type ThemeChoice = "dark" | "light" | "system";
const KEY = "enigmabrowser.theme";

function resolve(choice: ThemeChoice): "dark" | "light" {
  if (choice !== "system") return choice;
  return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

export function useTheme(): [ThemeChoice, (t: ThemeChoice) => void] {
  const [choice, setChoice] = useState<ThemeChoice>(() => (localStorage.getItem(KEY) as ThemeChoice | null) ?? "dark");
  useEffect(() => {
    const apply = () => document.documentElement.setAttribute("data-theme", resolve(choice));
    apply();
    localStorage.setItem(KEY, choice);
    const mq = window.matchMedia("(prefers-color-scheme: light)");
    mq.addEventListener("change", apply);
    return () => mq.removeEventListener("change", apply);
  }, [choice]);
  return [choice, setChoice];
}
