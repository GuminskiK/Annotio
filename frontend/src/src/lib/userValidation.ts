import type { UserUpdateData } from "../api/auth/types"

export const passwordRequirements = [
  { label: "At least 12 characters long", test: (value: string) => value.length >= 12 },
  { label: "Must contain at least one uppercase letter", test: (value: string) => /[A-Z]/.test(value) },
  { label: "Must contain at least one lowercase letter", test: (value: string) => /[a-z]/.test(value) },
  { label: "Must contain at least one digit", test: (value: string) => /\d/.test(value) },
  { label: "Must contain at least one special character", test: (value: string) => /[^a-zA-Z0-9]/.test(value) },
]

export function userUpdatePayload(username: string, password: string): UserUpdateData {
  const payload: UserUpdateData = {}
  if (username) payload.username = username
  if (password) payload.plain_password = password
  return payload
}

export function validateUserFields(username: string, password: string, confirmation: string) {
  const errors = { username: "", password: "", confirmPassword: "" }
  if (username) {
    if (!/^[a-zA-Z0-9_-]+$/.test(username)) {
      errors.username = "Username can contain only letters, numbers, underscores, and hyphens."
    }
    if (username.length < 3 || username.length > 40) {
      errors.username = "Username must be between 3 and 40 characters."
    }
  }
  if (password) {
    if (!passwordRequirements.every((requirement) => requirement.test(password))) {
      errors.password = "The password does not meet all security requirements."
    }
    if (password !== confirmation) errors.confirmPassword = "Passwords do not match."
  }
  return errors
}
