import React, { createContext, useContext, useState, useEffect, useCallback, useMemo } from 'react';
import { api } from '../api/axiosClient';
import { loginApi, loginMfaApi, logoutApi } from '@/api/auth/auth';
import type { User } from '../api/auth/types'


interface AuthContextType {
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  login: (username: string, password: string, rememberMe: boolean) => Promise<any>;
  loginMfa: (mfaCode: string, mfaToken: string, rememberMe: boolean) => Promise<any>;
  logout: () => Promise<boolean>;
  updateUser: (updatedData: User) => void;
}

type CurrentUserResponse = Omit<User, 'id'> & { user_id: string };

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const fetchUserProfile = useCallback(async () => {
    try {
      const response = await api.get<CurrentUserResponse>('/api/users/me');
      const currentUser: User = { ...response.data, id: response.data.user_id };
      setUser(currentUser);
      return currentUser;
    } catch (error) {
      setUser(null);
      return null;
    }
  }, []);

  useEffect(() => {
    const checkSession = async () => {
      await fetchUserProfile();
      setIsLoading(false);
    };
    checkSession();
  }, [fetchUserProfile]);

  useEffect(() => {
    const handleUnauthorized = () => {
      setUser(null); 
    };

    window.addEventListener('auth:unauthorized', handleUnauthorized);
    return () => {
      window.removeEventListener('auth:unauthorized', handleUnauthorized);
    };
  }, []);

  const login = useCallback(async (username: string, password: string, rememberMe: boolean) => {
    const response = await loginApi(username, password, rememberMe);

    if (response?.message === 'Logged in successfully!') {
      await fetchUserProfile();
    }
    return response;
  }, [fetchUserProfile]);


  const loginMfa = useCallback(async (mfaCode: string, mfaToken: string, rememberMe: boolean) => {
    const response = await loginMfaApi(mfaCode, mfaToken, rememberMe);
    await fetchUserProfile();
    return response;
  }, []);

  const logout = useCallback(async () => {
    try {
      const response = await logoutApi();
      if (response.status === 200) {
        setUser(null);
        return true;
      }
      return false;
    } catch (error) {
      console.error("Błąd podczas wylogowywania:", error);
      return false;
    }
  }, []);

  const updateUser = useCallback((updatedData: User) => {
    setUser(updatedData);
  }, []);

  const contextValue = useMemo(() => ({
    user,
    isAuthenticated: !!user,
    isLoading,
    login,
    loginMfa,
    logout,
    updateUser
  }), [user, isLoading, login, loginMfa, logout, updateUser]);

  return (
    <AuthContext.Provider value={contextValue}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within an AuthProvider');
  return context;
};