import { create } from 'zustand';
import { authService, UserData } from '../services/auth.service';
import { usePumpStore } from './pumps.store';
import { useNotificationStore } from './notification.store';

export type Role = 'admin' | 'pump_owner' | 'logistic' | 'investor' | 'employee';

interface AuthState {
  user: UserData | null;
  activeRole: Role | null;
  isAuthenticated: boolean;
  permissions: string[];
  isLoading: boolean;
  error: string | null;

  login: (emailOrPhone: string, password: string, rememberMe: boolean) => Promise<{ rolesCount: number }>;
  registerUser: (formData: { email: string; phone: string; name: string; password: string }) => Promise<void>;
  googleLogin: (idToken: string) => Promise<{ rolesCount: number }>;
  googleRegister: (data: {
    id_token: string;
    phone?: string;
    roles: string[];
    company_name?: string;
    gstin?: string;
    fleet_size?: number;
  }) => Promise<void>;
  verifyOTP: (emailOrPhone: string, code: string, purpose?: string) => Promise<any>;
  sendOTP: (emailOrPhone: string, emailFallback?: string) => Promise<void>;
  forgotPasswordRequest: (emailOrPhone: string) => Promise<void>;
  resetPassword: (emailOrPhone: string, newPassword: string, token: string) => Promise<void>;
  switchRole: (role: Role) => Promise<void>;
  logout: () => Promise<void>;
  initializeSession: () => void;
}

// Helper to set cookie
const setCookie = (name: string, value: string, days = 7) => {
  if (typeof window === 'undefined') return;
  const expires = new Date();
  expires.setTime(expires.getTime() + days * 24 * 60 * 60 * 1000);
  const secureFlag = window.location.protocol === 'https:' ? ';Secure' : '';
  document.cookie = `${name}=${value};expires=${expires.toUTCString()};path=/;SameSite=Lax${secureFlag}`;
};

// Helper to delete cookie
const deleteCookie = (name: string) => {
  if (typeof window === 'undefined') return;
  const secureFlag = window.location.protocol === 'https:' ? ';Secure' : '';
  document.cookie = `${name}=;expires=Thu, 01 Jan 1970 00:00:00 UTC;path=/;SameSite=Lax${secureFlag}`;
};

// Map role to permissions
const getPermissionsForRole = (role: Role): string[] => {
  switch (role) {
    case 'admin':
      return ['all_stations', 'manage_users', 'view_revenue', 'system_config', 'export_reports'];
    case 'pump_owner':
      return ['own_stations', 'manage_inventory', 'view_reports', 'manage_employees', 'view_sales'];
    case 'logistic':
      return ['fleet_status', 'manage_trips', 'fuel_dispatch', 'driver_attendance'];
    case 'investor':
      return ['view_analytics', 'view_financials', 'audit_logs'];
    case 'employee':
      return ['pump_attendance', 'process_sales', 'report_shortage'];
    default:
      return [];
  }
};

export const useAuthStore = create<AuthState>((set, get) => ({
  user: null,
  activeRole: null,
  isAuthenticated: false,
  permissions: [],
  isLoading: false,
  error: null,

  initializeSession: () => {
    if (typeof window === 'undefined') return;
    
    const accessToken = localStorage.getItem('fuelflux_accessToken');
    const storedUser = localStorage.getItem('fuelflux_user');
    const activeRole = localStorage.getItem('fuelflux_activeRole') as Role | null;

    if (accessToken && storedUser && authService.isAuthenticated()) {
      try {
        const user = JSON.parse(storedUser) as UserData;
        
        // Determine active role from user's roles
        let role: Role = activeRole && user.roles.includes(activeRole) 
          ? (activeRole as Role)
          : (user.roles[0] as Role) || 'employee';

        set({
          user,
          activeRole: role,
          isAuthenticated: true,
          permissions: getPermissionsForRole(role),
          error: null,
        });
      } catch (e) {
        get().logout();
      }
    }
  },

  login: async (emailOrPhone, password, rememberMe) => {
    set({ isLoading: true, error: null });
    try {
      const data = await authService.login(emailOrPhone, password, rememberMe);
      usePumpStore.getState().clearPumps();
      useNotificationStore.getState().clearAll();

      // Save user data & tokens (never auto-issue 2FA-protected admin session from standard login)
      localStorage.setItem('fuelflux_user', JSON.stringify(data.user));
      localStorage.setItem('fuelflux_accessToken', data.accessToken);
      localStorage.setItem('fuelflux_refreshToken', data.refreshToken);

      // Set cookies for Next.js Middleware
      setCookie('fuelflux_accessToken', data.accessToken, rememberMe ? 7 : 1);
      setCookie('fuelflux_refreshToken', data.refreshToken, rememberMe ? 7 : 1);

      const rolesCount = data.user.roles.length;
      const defaultRole = (data.user.roles.includes('pump_owner') ? 'pump_owner' : data.user.roles[0]) as Role;
      localStorage.setItem('fuelflux_activeRole', defaultRole);
      setCookie('fuelflux_activeRole', defaultRole, rememberMe ? 7 : 1);

      set({
        user: data.user,
        activeRole: defaultRole,
        isAuthenticated: true,
        permissions: getPermissionsForRole(defaultRole),
        isLoading: false,
        error: null,
      });

      return { rolesCount };
    } catch (err: any) {
      const errorMsg = err.message || 'Login failed. Please check your credentials.';
      set({ isLoading: false, error: errorMsg });
      throw new Error(errorMsg);
    }
  },

  registerUser: async (formData) => {
    set({ isLoading: true, error: null });
    try {
      const data = await authService.register(formData);
      usePumpStore.getState().clearPumps();
      useNotificationStore.getState().clearAll();

      localStorage.setItem('fuelflux_user', JSON.stringify(data.user));
      localStorage.setItem('fuelflux_accessToken', data.accessToken);
      localStorage.setItem('fuelflux_refreshToken', data.refreshToken);
      setCookie('fuelflux_accessToken', data.accessToken, 1);
      setCookie('fuelflux_refreshToken', data.refreshToken, 1);

      const initialRole = (data.user.roles[0] as Role) || 'pump_owner';
      localStorage.setItem('fuelflux_activeRole', initialRole);
      setCookie('fuelflux_activeRole', initialRole, 1);

      set({
        user: data.user,
        activeRole: initialRole,
        isAuthenticated: true,
        permissions: getPermissionsForRole(initialRole),
        isLoading: false,
        error: null,
      });
    } catch (err: any) {
      const errorMsg = err.message || 'Registration failed. Please try again.';
      set({ isLoading: false, error: errorMsg });
      throw new Error(errorMsg);
    }
  },

  googleLogin: async (idToken) => {
    set({ isLoading: true, error: null });
    try {
      const data = await authService.googleLogin(idToken);
      usePumpStore.getState().clearPumps();
      useNotificationStore.getState().clearAll();

      // Save user data & tokens
      localStorage.setItem('fuelflux_user', JSON.stringify(data.user));
      localStorage.setItem('fuelflux_accessToken', data.accessToken);
      localStorage.setItem('fuelflux_refreshToken', data.refreshToken);

      // Set cookies for Next.js Middleware
      setCookie('fuelflux_accessToken', data.accessToken, 7);
      setCookie('fuelflux_refreshToken', data.refreshToken, 7);

      const rolesCount = data.user.roles.length;

      // If user has only 1 role → auto-select it, skip role selection page
      if (rolesCount === 1) {
        const autoRole = data.user.roles[0] as Role;
        localStorage.setItem('fuelflux_activeRole', autoRole);
        setCookie('fuelflux_activeRole', autoRole, 7);
        set({
          user: data.user,
          activeRole: autoRole,
          isAuthenticated: true,
          permissions: getPermissionsForRole(autoRole),
          isLoading: false,
          error: null,
        });
      } else {
        const defaultRole = (data.user.roles.includes('pump_owner') ? 'pump_owner' : data.user.roles[0]) as Role;
        localStorage.setItem('fuelflux_activeRole', defaultRole);
        setCookie('fuelflux_activeRole', defaultRole, 7);
        // Multi-role user → let them choose on /select-role
        set({
          user: data.user,
          activeRole: defaultRole,
          isAuthenticated: true,
          permissions: getPermissionsForRole(defaultRole),
          isLoading: false,
          error: null,
        });
      }

      return { rolesCount };
    } catch (err: any) {
      const errorMsg = err.message || 'Google login failed. Please try again.';
      set({ isLoading: false, error: errorMsg });
      throw new Error(errorMsg);
    }
  },

  googleRegister: async (registerData) => {
    set({ isLoading: true, error: null });
    try {
      const data = await authService.googleRegister(registerData);
      usePumpStore.getState().clearPumps();
      useNotificationStore.getState().clearAll();

      localStorage.setItem('fuelflux_user', JSON.stringify(data.user));
      localStorage.setItem('fuelflux_accessToken', data.accessToken);
      localStorage.setItem('fuelflux_refreshToken', data.refreshToken);
      setCookie('fuelflux_accessToken', data.accessToken, 1);
      setCookie('fuelflux_refreshToken', data.refreshToken, 1);

      const initialRole = (data.user.roles[0] as Role) || 'pump_owner';
      localStorage.setItem('fuelflux_activeRole', initialRole);
      setCookie('fuelflux_activeRole', initialRole, 1);

      set({
        user: data.user,
        activeRole: initialRole,
        isAuthenticated: true,
        permissions: getPermissionsForRole(initialRole),
        isLoading: false,
        error: null,
      });
    } catch (err: any) {
      const errorMsg = err.message || 'Google registration failed. Please try again.';
      set({ isLoading: false, error: errorMsg });
      throw new Error(errorMsg);
    }
  },

  verifyOTP: async (emailOrPhone, code, purpose) => {
    set({ isLoading: true, error: null });
    try {
      const isEmail = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(emailOrPhone);
      const res = await authService.verifyOTP({
        ...(isEmail ? { email: emailOrPhone } : { phone: emailOrPhone }),
        otp: code,
        ...(purpose ? { purpose } : {}),
      });
      set({ isLoading: false });
      return res;
    } catch (err: any) {
      const errorMsg = err.message || 'OTP verification failed';
      set({ isLoading: false, error: errorMsg });
      throw new Error(errorMsg);
    }
  },

  sendOTP: async (emailOrPhone, emailFallback) => {
    set({ isLoading: true, error: null });
    try {
      const isEmail = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(emailOrPhone);
      await authService.sendOTP({
        ...(isEmail ? { email: emailOrPhone } : { phone: emailOrPhone }),
        ...(emailFallback ? { email: emailFallback } : {}),
      });
      set({ isLoading: false });
    } catch (err: any) {
      const errorMsg = err.message || 'Failed to send OTP';
      set({ isLoading: false, error: errorMsg });
      throw new Error(errorMsg);
    }
  },

  forgotPasswordRequest: async (emailOrPhone) => {
    set({ isLoading: true, error: null });
    try {
      const isEmail = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(emailOrPhone);
      await authService.sendOTP({
        ...(isEmail ? { email: emailOrPhone } : { phone: emailOrPhone }),
        purpose: 'reset',
      });
      set({ isLoading: false });
    } catch (err: any) {
      const errorMsg = err.message || 'Password reset request failed';
      set({ isLoading: false, error: errorMsg });
      throw new Error(errorMsg);
    }
  },

  resetPassword: async (emailOrPhone, newPassword, token) => {
    set({ isLoading: true, error: null });
    try {
      const isEmail = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(emailOrPhone);
      await authService.resetPassword({
        ...(isEmail ? { email: emailOrPhone } : { phone: emailOrPhone }),
        password: newPassword,
        token: token,
      });
      set({ isLoading: false });
    } catch (err: any) {
      const errorMsg = err.message || 'Password reset failed';
      set({ isLoading: false, error: errorMsg });
      throw new Error(errorMsg);
    }
  },

  switchRole: async (role) => {
    set({ isLoading: true, error: null });
    try {
      const user = get().user;
      if (!user) {
        throw new Error('User not authenticated');
      }

      const validRoles: Role[] = ['pump_owner', 'logistic', 'investor', 'employee', 'admin'];
      if (!validRoles.includes(role)) {
        throw new Error('Invalid role');
      }

      const assignedRoles = user.roles || [];
      const isAdmin = assignedRoles.some((r: string) => ['admin', 'superadmin'].includes(r));
      if (!assignedRoles.includes(role) && !isAdmin) {
        throw new Error('Access denied: requested role is not assigned to your account');
      }

      if (typeof window !== 'undefined') {
        localStorage.setItem('fuelflux_activeRole', role);
        setCookie('fuelflux_activeRole', role, 7);
      }

      set({
        user,
        activeRole: role,
        permissions: getPermissionsForRole(role),
        isLoading: false,
        error: null,
      });
    } catch (err: any) {
      const errorMsg = err.message || 'Failed to switch role';
      set({ isLoading: false, error: errorMsg });
      throw new Error(errorMsg);
    }
  },

  logout: async () => {
    try {
      await authService.logout();
    } catch (err) {
      console.error('Logout error:', err);
    } finally {
      if (typeof window !== 'undefined') {
        try {
          (window as any).google?.accounts?.id?.disableAutoSelect();
        } catch {}
        [
          'fuelflux_user',
          'fuelflux_accessToken',
          'fuelflux_refreshToken',
          'fuelflux_activeRole',
          'fuelflux_admin_accessToken',
          'fuelflux_admin_refreshToken',
          'fuelflux_admin_user',
          'fuelflux_employee_token',
          'fuelflux_employee_refresh',
          'fuelflux_employee_user',
          'fuelflux_logistic_vehicles',
          'fuelflux_vehicles_from_backend',
        ].forEach((k) => localStorage.removeItem(k));
        try {
          sessionStorage.removeItem('fuelflux_selected_plan');
        } catch {}
        deleteCookie('fuelflux_activeRole');
        deleteCookie('fuelflux_accessToken');
        deleteCookie('fuelflux_refreshToken');
        deleteCookie('fuelflux_admin_accessToken');
      }

      usePumpStore.getState().clearPumps();
      useNotificationStore.getState().clearAll();

      set({
        user: null,
        activeRole: null,
        isAuthenticated: false,
        permissions: [],
        error: null,
      });
    }
  },
}));
