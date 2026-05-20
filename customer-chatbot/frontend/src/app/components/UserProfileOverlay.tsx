'use client';

import UserProfileTable from './UserProfileTable';
import { useAuth } from '../contexts/AuthContext';
import { clearAiEngineToken } from '../../services/auth/tokenStorage';

export default function UserProfileOverlay() {
  const {
    isLoggedIn,
    isLoading,
    userInfo,
    setIsLoggedIn,
    setUserInfo,
    setError,
  } = useAuth();

  if (isLoading || !isLoggedIn || !userInfo) {
    return null;
  }

  const handleLogout = () => {
    // Clear tokens from localStorage
    clearAiEngineToken();
    localStorage.removeItem('user_info');

    setIsLoggedIn(false);
    setUserInfo(null);
    setError('');
  };

  return (
    <>
      <div style={{ height: 64, width: '100%' }} />
      <div
        style={{
          position: 'fixed',
          top: 0,
          left: 0,
          width: '100vw',
          height: 64,
          zIndex: 1000,
          backgroundColor: '#2563eb',
          borderBottom: '1px solid #1d4ed8',
          boxShadow: '0 1px 2px rgba(0, 0, 0, 0.05)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '0 16px',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <div style={{ color: '#ffffff', fontSize: 18, fontWeight: 700 }}>
            Customer Chatbot
          </div>
        </div>
        <UserProfileTable userInfo={userInfo} onLogout={handleLogout} />
      </div>
    </>
  );
}
