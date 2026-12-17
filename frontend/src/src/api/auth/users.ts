import { api } from '../axiosClient';
import type { UserReadData, User, UserCreateData, UserUpdateData } from './types';

export type BusinessRole = 'requester' | 'worker' | 'auditor';

export const addUserRole = async (userId: string, role: BusinessRole): Promise<UserReadData> => {
    const response = await api.patch(`/api/users/${userId}/roles`, { role });
    return response.data;
};

export const addMyRole = async (
    role: Exclude<BusinessRole, 'worker'>,
): Promise<{ roles: BusinessRole[] }> => {
    const response = await api.patch('/api/users/me/access', { role });
    return response.data;
};

export const deleteMyAccount = async (): Promise<void> => {
    await api.delete('/api/users/me', { data: { confirm_forfeit: true } });
};


export const createUser = async (userData: UserCreateData): Promise<any> => {
    const response = await api.post('/api/users', userData, {
        headers: {
            'Content-Type': 'application/json' 
        }
    });
    return response.data;
};

export const getUserProfile = async (userId: string): Promise<User> => {
    const response = await api.get(`/api/users/${userId}`);
    return response.data;
};

export const getAllUsers = async (): Promise<UserReadData[]> => {
    const response = await api.get('/api/users');
    return response.data;
}

export const updateUser = async (userData: UserUpdateData): Promise<any> => {
    const response = await api.patch('/api/users/me', userData, {
        headers: {
            'Content-Type': 'application/json' 
        }
    });
    return response.data;
};

export const updateUserAdmin = async (userData: UserUpdateData, userId: string): Promise<any> => {
    
    const response = await api.patch(`/api/users/${userId}`, userData, {
        headers: {
            'Content-Type': 'application/json' 
        }
    });
    return response.data;
};

export const setUserBlocked = async (userId: string, isBlocked: boolean): Promise<UserReadData> => {
    const response = await api.patch(`/api/users/${userId}/blocked`, { is_blocked: isBlocked });
    return response.data;
};

export const uploadAvatarFile = async (file: File): Promise<any> => {
    const formData = new FormData();
    formData.append('file', file);

    const response = await api.post('/api/users/me/avatar', formData, {
        headers: {
            'Content-Type': undefined,
        },
    });
    
    return response.data;
};