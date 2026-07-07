'use client';

import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import AdminAssistant from './components/AdminAssistant';
import EmployeeAssistant from './components/EmployeeAssistant';
import { useSession, signOut } from 'next-auth/react';
import { useAuth } from './contexts/AuthContext';
import { API_BASE_URL } from '../services/api/client';

type AssistantType = 'admin' | 'employee' | null;

interface Assistant {
  id: string;
  name: string;
  emoji: string;
  color: string;
}

export default function Home() {
  const router = useRouter();
  const [activeAssistant, setActiveAssistant] = useState<AssistantType>(null);
  const { 
    isLoggedIn, 
    userInfo, 
    isLoading, 
    error,
    setError, 
    setIsLoggedIn, 
    setUserInfo,
    setIsLoading
  } = useAuth();
  
  // Debug userInfo changes
  useEffect(() => {
    console.log('userInfo in page component:', userInfo);
    if (userInfo?.picture) {
      console.log('Picture URL:', userInfo.picture);
    }
  }, [userInfo]);
  const { data: session, status } = useSession();

  const assistants: Assistant[] = [
    //{ id: 'admin', name: 'Admin Assistant', emoji: '👔', color: 'bg-green-100 hover:bg-green-200' },
    { id: 'employee', name: 'Employee Assistant', emoji: '👷', color: 'bg-blue-100 hover:bg-blue-200' },
  ];

  // Handle OAuth callback parameters
  useEffect(() => {
    const handleAuthCallback = async () => {
      // Check for existing token first
      const existingToken = localStorage.getItem('access_token');
      const existingUserInfo = localStorage.getItem('user_info');
      console.log(existingUserInfo)
      if (existingToken) {
        setIsLoggedIn(true);
        if (existingUserInfo) {
          try {
            setUserInfo(JSON.parse(existingUserInfo));
          } catch (e) {
            console.warn('Failed to parse stored user info:', e);
          }
        }
        setIsLoading(false);
        return;
      }

      const urlParams = new URLSearchParams(window.location.search);
      const accessToken = urlParams.get('access_token');
      const tokenType = urlParams.get('token_type');
      const authError = urlParams.get('error');

      if (authError) {
        setError(`Authentication failed: ${decodeURIComponent(authError)}`);
        // Clear error params from URL
        window.history.replaceState({}, document.title, window.location.pathname);
        setIsLoading(false);
        return;
      }

      if (accessToken) {
        // Store the tokens
        console.log('Access token:', accessToken);
        localStorage.setItem('access_token', accessToken);
        localStorage.setItem('token_type', tokenType || 'bearer');
        
        // Try to get user info from token (decode JWT) or make API call
        try {
          // Decode JWT to get user info (basic approach)
          const tokenParts = accessToken.split('.');
          if (tokenParts.length === 3) {
            const payload = JSON.parse(atob(tokenParts[1]));
            console.log(payload);
            if (payload.email) {
              // Store basic user info from token
              const basicUserInfo = { 
                name: payload.name, 
                email: payload.email, 
                picture: payload.picture 
              };
              localStorage.setItem('user_info', JSON.stringify(basicUserInfo));
              
              // Save user info to file
              try {
                const response = await fetch('/api/users', {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({
                    name: basicUserInfo.name,
                    email: basicUserInfo.email,
                    picture: basicUserInfo.picture
                  }),
                });
                
                if (!response.ok) {
                  const error = await response.json();
                  console.error('Failed to save user info:', error);
                }
              } catch (error) {
                console.error('Error saving user info:', error);
                // Non-blocking error - we still want to log the user in
              }
              
              setUserInfo(basicUserInfo);
              setIsLoggedIn(true);
              setError(''); // Clear any previous errors
              console.log('Login successful!');
              
              // Clear OAuth params from URL
              window.history.replaceState({}, document.title, window.location.pathname);
            }
          }
        } catch (e) {
          console.warn('Failed to decode token:', e);
          setError('Failed to process authentication. Please try again.');
        }
        
        // Clear the URL parameters
        window.history.replaceState({}, document.title, window.location.pathname);
      }
      setIsLoading(false);
    };

    handleAuthCallback();
  }, [setError, setIsLoggedIn, setUserInfo]);

  const handleBack = () => {
    setActiveAssistant(null);
  };

  if (isLoading) {
    return (
      <div className="flex flex-1 flex-col justify-center items-center min-h-screen w-full h-full bg-white">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-gray-900"></div>
        <p className="mt-4 text-gray-600">Loading...</p>
      </div>
    );
  }

  if (!isLoggedIn) {
    return (
      <div className="flex flex-1 flex-col justify-center items-center min-h-screen w-full h-full bg-white p-4">
        <h1 className="text-4xl font-bold mb-8 text-center text-gray-800">
          Choose your assistant
        </h1>
        <div className="bg-white p-8 rounded-lg shadow-md w-full max-w-md">
          <h2 className="text-2xl font-semibold mb-6 text-center text-gray-800">Sign in to continue</h2>
          
          {error && (
            <div className="mb-4 p-3 bg-red-100 border border-red-400 text-red-700 rounded">
              {error}
            </div>
          )}
          
          <div className="flex items-center justify-center mb-6">
            <span className="px-4 text-sm text-gray-500">or</span>
          </div>
          
          <div className="w-full">
            <table className="w-full border-collapse">
              <tbody>
                <tr>
                  <td className="w-1/2 pr-2">
                    <button
                      type="button"
                      onClick={() => router.push('/auth/signin')}
                      className="w-full bg-indigo-600 hover:bg-indigo-700 text-white font-bold py-2 px-4 rounded focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-indigo-500"
                    >
                      Sign In
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen w-full flex-col bg-white">
      <div className="w-full bg-white shadow-sm px-4 sm:px-6 lg:px-8 flex items-center justify-between h-16" />

      <main className={`w-full flex-1 min-h-0 ${activeAssistant ? 'bg-gray-100 p-0 overflow-hidden' : 'px-4 sm:px-6 lg:px-8 py-10'}`}>
        {!activeAssistant ? (
          <div className="w-full max-w-6xl mx-auto flex flex-col items-center">
            <h1 className="text-4xl font-bold mb-8 text-center text-gray-800">
              Welcome, {userInfo?.name || 'User'}!
            </h1>
            <div className="w-full">
              <div className="bg-white rounded-lg shadow-md border border-gray-200 overflow-hidden">
                <div className="flex flex-wrap items-center justify-center gap-8 p-6">
                  {assistants.map((assistant) => (
                    <div key={assistant.id} className="text-center">
                      <button
                        onClick={() => setActiveAssistant(assistant.id as AssistantType)}
                        className={`p-8 rounded-2xl shadow-md transition-all duration-200 flex flex-col items-center justify-center h-64 w-72 ${assistant.color} border-2 border-transparent hover:border-blue-300 transform hover:scale-105`}
                        aria-label={`Open ${assistant.name} assistant`}
                      >
                        <span className="text-6xl mb-6" role="img" aria-hidden="true">
                          {assistant.emoji}
                        </span>
                        <h2 className="text-2xl font-semibold text-gray-800">
                          {assistant.name}
                        </h2>
                        <p className="mt-2 text-gray-600">Click to start chatting</p>
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        ) : activeAssistant === 'admin' ? (
          <AdminAssistant onBack={handleBack} />
        ) : (
          <EmployeeAssistant onBack={handleBack} />
        )}
      </main>
    </div>
  );
}
