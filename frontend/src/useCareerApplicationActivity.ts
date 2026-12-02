import { useEffect, useState } from "react";
import { api, type CareerApplicationActivity } from "./api";
import { careerApplicationRequestErrorMessage } from "./career-application-utils";

type CareerApplicationActivityOptions = {
  applicationId: string | null;
  updatedAt: string | null;
};

export function useCareerApplicationActivity({ applicationId, updatedAt }: CareerApplicationActivityOptions) {
  const [activity, setActivity] = useState<CareerApplicationActivity[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let current = true;
    if (!applicationId) {
      setActivity([]);
      setError(null);
      setLoading(false);
      return () => { current = false; };
    }

    setActivity([]);
    setLoading(true);
    setError(null);
    void api.careerApplicationActivity(applicationId)
      .then((result) => { if (current) setActivity(result.events); })
      .catch((requestError) => {
        if (current) {
          setError(careerApplicationRequestErrorMessage(requestError, "Не удалось загрузить историю вакансии."));
        }
      })
      .finally(() => { if (current) setLoading(false); });

    return () => { current = false; };
  }, [applicationId, updatedAt, reloadKey]);

  return {
    activity,
    loading,
    error,
    clear: () => {
      setActivity([]);
      setError(null);
    },
    refresh: () => setReloadKey((value) => value + 1),
  };
}
