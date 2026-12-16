import {
  DialogButton,
  Focusable,
  PanelSection,
  PanelSectionRow,
  ToggleField,
} from "@decky/ui";
import { FC, useEffect, useState } from "react";
import {
  FomodGroup,
  FomodOption,
  PendingFomodSession,
  apiCancelFomodInstall,
  apiCompleteFomodInstall,
  apiGetFomodImageDataUri,
  applySteamLaunchOptions,
} from "../api";

interface Props {
  session: PendingFomodSession;
  onFinished: () => void;
}

export const FomodWizardModal: FC<Props> = ({ session, onFinished }) => {
  const steps = session.config.steps;
  const [stepIdx, setStepIdx] = useState<number>(0);
  const [selections, setSelections] = useState<Record<string, Record<string, string[]>>>({});
  const [focusedDesc, setFocusedDesc] = useState<string>("");
  const [previewUri, setPreviewUri] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState<boolean>(false);

  // Inicializa opcoes padrao (Required, Recommended ou primeira de SelectExactlyOne)
  useEffect(() => {
    const initial: Record<string, Record<string, string[]>> = {};
    for (const step of steps) {
      initial[step.name] = {};
      for (const group of step.groups) {
        if (group.group_type === "SelectAll") {
          initial[step.name][group.name] = group.options.map((o) => o.name);
        } else if (group.group_type === "SelectExactlyOne") {
          const rec =
            group.options.find((o) => o.type_name === "Recommended" || o.type_name === "Required") ??
            group.options[0];
          initial[step.name][group.name] = rec ? [rec.name] : [];
        } else {
          const defaults = group.options
            .filter((o) => o.type_name === "Required" || o.type_name === "Recommended")
            .map((o) => o.name);
          if (group.group_type === "SelectAtLeastOne" && defaults.length === 0 && group.options[0]) {
            defaults.push(group.options[0].name);
          }
          initial[step.name][group.name] =
            group.group_type === "SelectAtMostOne" ? defaults.slice(0, 1) : defaults;
        }
      }
    }
    setSelections(initial);
    setStepIdx(0);
  }, [session.session_id]);

  const currentStep = steps[stepIdx];

  const handlePreview = async (opt: FomodOption) => {
    setFocusedDesc(opt.description || "Sem descricao adicional para esta opcao.");
    if (opt.image_path) {
      const uri = await apiGetFomodImageDataUri(session.session_id, opt.image_path);
      setPreviewUri(uri);
    } else {
      setPreviewUri(null);
    }
  };

  const toggleOption = (stepName: string, group: FomodGroup, opt: FomodOption, checked: boolean) => {
    if (opt.type_name === "Required" || group.group_type === "SelectAll") {
      return;
    }
    void handlePreview(opt);

    setSelections((prev) => {
      const stepMap = { ...(prev[stepName] ?? {}) };
      const currentList = [...(stepMap[group.name] ?? [])];

      if (group.group_type === "SelectExactlyOne") {
        stepMap[group.name] = [opt.name];
      } else if (group.group_type === "SelectAtMostOne") {
        stepMap[group.name] = checked ? [opt.name] : [];
      } else {
        const nextList = checked
          ? Array.from(new Set([...currentList, opt.name]))
          : currentList.filter((n) => n !== opt.name);
        if (group.group_type === "SelectAtLeastOne" && nextList.length === 0) {
          return prev;
        }
        stepMap[group.name] = nextList;
      }

      return { ...prev, [stepName]: stepMap };
    });
  };

  const handleConfirmInstall = async () => {
    setSubmitting(true);
    try {
      const res = await apiCompleteFomodInstall(session.session_id, selections);
      applySteamLaunchOptions(session.app_id, res.deploy.recommended_launch_options);
      onFinished();
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancel = async () => {
    setSubmitting(true);
    try {
      await apiCancelFomodInstall(session.session_id);
      onFinished();
    } finally {
      setSubmitting(false);
    }
  };

  if (!currentStep) return null;

  return (
    <div
      style={{
        background: "#101822",
        border: "2px solid #1a9fff",
        borderRadius: "14px",
        padding: "18px",
        marginBottom: "20px",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <div style={{ fontSize: "12px", color: "#66c0f4", fontWeight: 700 }}>
            INSTALADOR FOMOD NO CONTROLE &bull; PASSO {stepIdx + 1} DE {steps.length}
          </div>
          <h2 style={{ margin: "4px 0 10px 0", fontSize: "20px" }}>
            {session.config.module_name} — {currentStep.name}
          </h2>
        </div>
      </div>

      <div style={{ display: "flex", gap: "18px", alignItems: "flex-start" }}>
        <div style={{ flex: 1 }}>
          {currentStep.groups.map((group) => {
            const chosen = selections[currentStep.name]?.[group.name] ?? [];
            return (
              <PanelSection key={group.name} title={`${group.name} (${group.group_type})`}>
                {group.options.map((opt) => {
                  const isChecked = chosen.includes(opt.name);
                  const isLocked =
                    opt.type_name === "Required" || group.group_type === "SelectAll";
                  const badge =
                    opt.type_name === "Recommended"
                      ? " [Recomendado]"
                      : opt.type_name === "Required"
                      ? " [Obrigatorio]"
                      : "";
                  return (
                    <PanelSectionRow key={opt.name}>
                      <div onFocus={() => void handlePreview(opt)}>
                        <ToggleField
                          label={`${opt.name}${badge}`}
                          description={opt.description ? opt.description.slice(0, 90) : undefined}
                          checked={isChecked}
                          disabled={isLocked || submitting}
                          onChange={(val) => toggleOption(currentStep.name, group, opt, val)}
                        />
                      </div>
                    </PanelSectionRow>
                  );
                })}
              </PanelSection>
            );
          })}
        </div>

        {(previewUri || focusedDesc) && (
          <div
            style={{
              width: "260px",
              background: "#1b2838",
              borderRadius: "10px",
              padding: "12px",
              flexShrink: 0,
            }}
          >
            {previewUri && (
              <img
                src={previewUri}
                alt="Previa FOMOD"
                style={{
                  width: "100%",
                  maxHeight: "160px",
                  objectFit: "contain",
                  borderRadius: "8px",
                  marginBottom: "8px",
                }}
              />
            )}
            <div style={{ fontSize: "13px", lineHeight: 1.4, color: "#dce4ec" }}>
              {focusedDesc}
            </div>
          </div>
        )}
      </div>

      <Focusable
        style={{
          display: "flex",
          justifyContent: "space-between",
          gap: "12px",
          marginTop: "14px",
        }}
      >
        <DialogButton
          style={{ width: "160px" }}
          disabled={submitting}
          onClick={() => void handleCancel()}
        >
          Cancelar Mod
        </DialogButton>

        <div style={{ display: "flex", gap: "10px" }}>
          {stepIdx > 0 && (
            <DialogButton
              style={{ width: "140px" }}
              disabled={submitting}
              onClick={() => setStepIdx((i) => i - 1)}
            >
              Voltar Passo
            </DialogButton>
          )}
          {stepIdx < steps.length - 1 ? (
            <DialogButton
              style={{ width: "160px" }}
              disabled={submitting}
              onClick={() => setStepIdx((i) => i + 1)}
            >
              Proximo Passo
            </DialogButton>
          ) : (
            <DialogButton
              style={{ width: "200px", background: "#1a9fff", color: "#fff" }}
              disabled={submitting}
              onClick={() => void handleConfirmInstall()}
            >
              Concluir Instalacao
            </DialogButton>
          )}
        </div>
      </Focusable>
    </div>
  );
};
