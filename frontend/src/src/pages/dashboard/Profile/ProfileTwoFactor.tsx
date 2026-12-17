import { useState } from "react";
import { enable2FA, disable2FA, setup2FA } from "@/api/auth/totp";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/context/AuthContext";
import { Check, Copy } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { toast } from "sonner";

export function ProfileTwoFactor() {
  const { user, updateUser: updateAuthUser } = useAuth();
  const is_totp_enabled = user?.is_totp_enabled || false;

  const [isTotpEnabledState, setIsTotpEnabledState] = useState(is_totp_enabled)
  const [isModalOpen, setIsModalOpen] = useState(false)
  const [totpStep, setTotpStep] = useState<"setup" | "disable" | "backup">("setup")
  const [qrCodeUri, setQrCodeUri] = useState<string>("")
  const [secretKey, setSecretKey] = useState<string>("")
  const [totpCode, setTotpCode] = useState("")
  const [isSubmitting2FA, setIsSubmitting2FA] = useState(false)
  const [backupCodes, setBackupCodes] = useState<string[]>([])
  const [codesCopied, setCodesCopied] = useState(false)

  const closeTwoFactorModal = () => {
    setIsModalOpen(false)
    setBackupCodes([])
    setCodesCopied(false)
    setTotpStep("setup")
  }


  // --- OBSŁUGA 2FA ---

  const handleStart2FASetup = async () => {
    try {
      // Pobieramy secret oraz url do QR
      const data = await setup2FA()
      // Oczekujemy np. { secret: "ABC...", qr_code_uri: "otpauth://totp/..." }
      setQrCodeUri(data.qr_code_uri || data.totp_uri)
      setSecretKey(data.secret)
      setTotpStep("setup")
      setTotpCode("")
      setIsModalOpen(true)
    } catch (error) {
      console.error("2FA Setup failed:", error)
      toast.error("Could not generate two-factor authentication setup data.")
    }
  }

  const handleStart2FADisable = () => {
    setTotpStep("disable")
    setTotpCode("")
    setIsModalOpen(true)
  }

  const handleConfirm2FA = async () => {
    const validCode =
      totpStep === "setup"
        ? /^\d{6}$/.test(totpCode)
        : /^\d{6}$/.test(totpCode) || /^[A-Z0-9]{8}$/.test(totpCode);
    if (!validCode) {
      toast.error(
        totpStep === "setup"
          ? "Enter a valid 6-digit TOTP code."
          : "Enter a TOTP code or an 8-character backup code.",
      );
      return
    }

    setIsSubmitting2FA(true)

    try {
      if (totpStep === "setup") {
        const response = await enable2FA(totpCode)
        setIsTotpEnabledState(true)
        if (user) updateAuthUser({ ...user, is_totp_enabled: true })
        setBackupCodes(response.backup_codes || [])
        setCodesCopied(false)
        setTotpStep("backup")
        toast.success("Two-factor authentication has been enabled.")
      } else {
        await disable2FA(totpCode)
        setIsTotpEnabledState(false)
        if (user) updateAuthUser({ ...user, is_totp_enabled: false })
        toast.success("Two-factor authentication has been disabled.")
      }
      if (totpStep === "disable") {
        setIsModalOpen(false)
      }
    } catch (error: any) {
      console.error("2FA Action failed:", error)
      toast.error(error.response?.data?.detail || "Invalid two-factor authentication code. Try again.")
    } finally {
      setIsSubmitting2FA(false)
    }
  }

  return (
    <>
      {/* Two-factor authentication */}
      <div className="flex flex-row gap-4 justify-start items-center">
        {/* Usunięto max-w-md i mx-w-full */}
        <Card className="flex flex-col items-center w-full gap-4">
          <div className="font-medium text-center">
            Two-Factor Authentication (2FA):
            <span className={isTotpEnabledState ? " text-green-600 font-semibold" : " text-destructive font-semibold"}>
              {isTotpEnabledState ? " Enabled" : " Disabled"}
            </span>
          </div>

          <Button
            variant={isTotpEnabledState ? "destructive" : "default"}
            onClick={isTotpEnabledState ? handleStart2FADisable : handleStart2FASetup}
            className="w-full"
          >
            {isTotpEnabledState ? "Disable 2FA" : "Enable 2FA"}
          </Button>
        </Card>
      </div>

      <Dialog open={isModalOpen} onOpenChange={(open) => {
        if (open) {
          setIsModalOpen(true)
        } else {
          closeTwoFactorModal()
        }
      }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>
              {totpStep === "setup" ? "Set up two-factor authentication" : totpStep === "backup" ? "Save backup codes" : "Disable 2FA"}
            </DialogTitle>
            <DialogDescription>
              {totpStep === "setup"
                ? "Scan the QR code with an authenticator app (such as Google Authenticator), then enter the generated code."
                : totpStep === "backup"
                  ? "Store these codes somewhere safe. They are shown only once and are not stored in your browser."
                  : "To confirm that you want to disable 2FA, enter the current code from your authenticator app or a backup code."}
            </DialogDescription>
          </DialogHeader>

          <div className="flex flex-col items-center gap-4 py-4">
            {totpStep === "setup" && qrCodeUri && (
              <div className="flex flex-col items-center gap-2 border p-4 rounded-lg bg-white">
                <QRCodeSVG value={qrCodeUri} size={180} />
                {secretKey && (
                  <p className="text-xs text-muted-foreground font-mono mt-2 break-all max-w-xs text-center">
                    Manual setup key: {secretKey}
                  </p>
                )}
              </div>
            )}

            {totpStep === "backup" ? (
              <div className="w-full space-y-4">
                <div className="grid grid-cols-2 gap-2 rounded-md border bg-muted/40 p-4 font-mono text-sm">
                  {backupCodes.map((backupCode) => <span key={backupCode}>{backupCode}</span>)}
                </div>
                <Button className="w-full" variant="outline" onClick={async () => {
                  await navigator.clipboard.writeText(backupCodes.join("\n"))
                  setCodesCopied(true)
                }}>
                  {codesCopied ? <Check className="mr-2 h-4 w-4" /> : <Copy className="mr-2 h-4 w-4" />}
                  {codesCopied ? "Copied" : "Copy all codes"}
                </Button>
              </div>
            ) : <Field className="w-full">
              <FieldLabel htmlFor="totp-code" className="text-center block">
                TOTP verification code
              </FieldLabel>
              <Input
                id="totp-code"
                type="text"
                inputMode={totpStep === "setup" ? "numeric" : "text"}
                maxLength={totpStep === "setup" ? 6 : 8}
                placeholder={totpStep === "setup" ? "123456" : "TOTP or backup code"}
                className="text-center text-lg tracking-widest font-mono"
                value={totpCode}
                onChange={(event) =>
                  setTotpCode(
                    totpStep === "setup"
                      ? event.target.value.replace(/\D/g, "")
                      : event.target.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase(),
                  )
                }
              />
            </Field>}
          </div>

          <DialogFooter className="flex gap-2 sm:justify-end">
            <Button variant="outline" onClick={closeTwoFactorModal}>
              Close
            </Button>
            {totpStep !== "backup" && <Button
              onClick={handleConfirm2FA}
              disabled={
                !(
                  (totpStep === "setup" && /^\d{6}$/.test(totpCode)) ||
                  (totpStep === "disable" &&
                    (/^\d{6}$/.test(totpCode) || /^[A-Z0-9]{8}$/.test(totpCode)))
                ) || isSubmitting2FA
              }
              variant={totpStep === "disable" ? "destructive" : "default"}
            >
              {isSubmitting2FA ? "Verifying..." : totpStep === "setup" ? "Enable 2FA" : "Disable 2FA"}
            </Button>}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
