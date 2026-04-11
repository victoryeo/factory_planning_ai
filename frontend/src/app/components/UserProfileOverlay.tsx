'use client';

import UserProfileTable from './UserProfileTable';
import { useAuth } from '../contexts/AuthContext';
import { useState } from 'react';

export default function UserProfileOverlay() {
  const { isLoggedIn, isLoading, userInfo, setIsLoggedIn, setUserInfo, setError } = useAuth();
  const [isManualMode, setIsManualMode] = useState(false);

  if (isLoading || !isLoggedIn || !userInfo) {
    return null;
  }

  const handleLogout = () => {
    // Clear tokens from localStorage
    localStorage.removeItem('access_token');
    localStorage.removeItem('token_type');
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
            {isManualMode ? 'Factory Manual Planner' : 'Factory AI Assistant'}
          </div>
          <button
            type="button"
            onClick={() => setIsManualMode((prev) => !prev)}
            style={{
              backgroundColor: '#ffffff',
              color: '#1d4ed8',
              border: '1px solid #bfdbfe',
              borderRadius: 999,
              padding: '6px 12px',
              fontSize: 13,
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            Switch to {isManualMode ? 'AI Mode' : 'Manual Mode'}
          </button>
        </div>
        <UserProfileTable userInfo={userInfo} onLogout={handleLogout} />
      </div>
    </>
  );
}
