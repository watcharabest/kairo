"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import {
  playAlert as playAlertSynth,
  playClick as playClickSynth,
  playPulse as playPulseSynth,
  playStep as playStepSynth,
  readTerminalAudioPreference,
  setTerminalAudioEnabled,
  unlockTerminalAudio,
  writeTerminalAudioPreference,
} from "@/lib/terminalAudio";

export interface TerminalAudioContextValue {
  enabled: boolean;
  toggle: () => void;
  playClick: (force?: boolean) => void;
  playStep: () => void;
  playAlert: () => void;
  playPulse: () => void;
}

const noop = () => {};

const DEFAULT_CONTEXT: TerminalAudioContextValue = {
  enabled: false,
  toggle: noop,
  playClick: noop,
  playStep: noop,
  playAlert: noop,
  playPulse: noop,
};

const TerminalAudioContext =
  createContext<TerminalAudioContextValue>(DEFAULT_CONTEXT);

export function TerminalAudioProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const [enabled, setEnabled] = useState(false);

  useEffect(() => {
    const pref = readTerminalAudioPreference();
    setEnabled(pref);
    setTerminalAudioEnabled(pref);
  }, []);

  const toggle = useCallback(() => {
    setEnabled((prev) => {
      const next = !prev;
      setTerminalAudioEnabled(next);
      writeTerminalAudioPreference(next);
      if (next) {
        unlockTerminalAudio();
        playClickSynth(true);
      }
      return next;
    });
  }, []);

  const value = useMemo<TerminalAudioContextValue>(
    () => ({
      enabled,
      toggle,
      playClick: playClickSynth,
      playStep: playStepSynth,
      playAlert: playAlertSynth,
      playPulse: playPulseSynth,
    }),
    [enabled, toggle],
  );

  return (
    <TerminalAudioContext.Provider value={value}>
      {children}
    </TerminalAudioContext.Provider>
  );
}

export function useTerminalAudio(): TerminalAudioContextValue {
  return useContext(TerminalAudioContext);
}
