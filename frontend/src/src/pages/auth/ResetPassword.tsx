import { useState } from "react";
import type React from "react";
import { Link, useSearchParams } from "react-router-dom";
import { changePasswordApi } from "@/api/auth/auth";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PasswordInput } from "@/components/custom/PasswordInput";
import { PasswordRequirements } from "@/components/custom/PasswordRequirements";
import { passwordRequirements } from "@/lib/userValidation";
import { Label } from "@/components/ui/label";

export default function ResetPassword() {
  const [searchParams] = useSearchParams();
  const token = searchParams.get("token");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const handleSubmit = async (event: React.SubmitEvent) => {
    event.preventDefault();
    setError("");
    if (!token) {
      setError("The password reset link is invalid or incomplete.");
      return;
    }
    if (password !== confirmation) {
      setError("Passwords do not match.");
      return;
    }
    if (!passwordRequirements.every((requirement) => requirement.test(password))) {
      setError("The password does not meet all security requirements.");
      return;
    }
    try {
      const response = await changePasswordApi(token, password);
      setMessage(response.message || "Your password has been changed.");
    } catch (requestError: any) {
      setError(requestError.response?.data?.detail || "The password reset link has expired or is invalid.");
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-md">
        <CardHeader>
          <CardTitle className="text-2xl">Set a new password</CardTitle>
        </CardHeader>
        <CardContent>
          {message ? (
            <div className="flex flex-col items-start gap-6 text-sm">
              <p className="self-center">{message}</p>
              <Link className="self-center text-primary underline underline-offset-4" to="/login">Go to login</Link>
            </div>
          ) : (
            <form className="space-y-5" onSubmit={handleSubmit}>
              <div className="grid gap-2"><Label htmlFor="new-password">New password</Label><PasswordInput id="new-password" value={password} onChange={(event) => setPassword(event.target.value)} required /><PasswordRequirements password={password} inputId="new-password" /></div>
              <div className="grid gap-2"><Label htmlFor="confirm-password">Confirm password</Label><PasswordInput id="confirm-password" value={confirmation} onChange={(event) => setConfirmation(event.target.value)} required /></div>
              {error && <p className="text-sm text-destructive">{error}</p>}
              <Button className="w-full" type="submit">Change password</Button>
            </form>
          )}
        </CardContent>
      </Card>
    </main>
  );
}
