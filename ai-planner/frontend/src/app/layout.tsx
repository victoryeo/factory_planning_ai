import type { Metadata } from 'next';
import { Inter } from 'next/font/google';
import { SessionProvider } from 'next-auth/react'
import { AuthProvider } from './contexts/AuthContext';
import UserProfileOverlay from './components/UserProfileOverlay';
import './globals.css';

const inter = Inter({ subsets: ['latin'] });

export const metadata: Metadata = {
  title: 'Factory AI Assistant',
  description: 'Your factory AI assistant',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" style={{ height: '100%' }}>
      <body className={inter.className} style={{ minHeight: '100vh', height: '100%', width: '100%' }}>
        <SessionProvider>
          <AuthProvider>
            <UserProfileOverlay />
            {children}
          </AuthProvider>
        </SessionProvider>
      </body>
    </html>
  );
}
