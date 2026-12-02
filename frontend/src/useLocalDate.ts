import { useEffect, useState } from "react";
import {
  formatLocalDate,
  millisecondsUntilNextLocalDay,
} from "./local-date";

export function useLocalDate() {
  const [localDate, setLocalDate] = useState(() => formatLocalDate());

  useEffect(() => {
    let timerId: number | undefined;
    const scheduleNextCheck = () => {
      if (timerId !== undefined) window.clearTimeout(timerId);
      timerId = window.setTimeout(
        syncLocalDate,
        millisecondsUntilNextLocalDay(),
      );
    };
    const syncLocalDate = () => {
      const currentDate = formatLocalDate();
      setLocalDate((previousDate) => (
        previousDate === currentDate ? previousDate : currentDate
      ));
      scheduleNextCheck();
    };
    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible") syncLocalDate();
    };

    syncLocalDate();
    window.addEventListener("focus", syncLocalDate);
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      if (timerId !== undefined) window.clearTimeout(timerId);
      window.removeEventListener("focus", syncLocalDate);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, []);

  return localDate;
}
