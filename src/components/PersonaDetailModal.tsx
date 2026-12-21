import React, { useState, useEffect, useRef } from 'react';
import {
  StyleSheet,
  View,
  Text,
  Modal,
  ScrollView,
  TouchableOpacity,
  TextInput,
  Image,
  Dimensions,
  Platform,
  Share,
  ActivityIndicator,
  Animated,
  Easing,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import Svg, { Path, Circle, Defs, LinearGradient, Stop, Rect } from 'react-native-svg';
import MarkdownText from './MarkdownText';
import ReportContentModal from './ReportContentModal';
import { PersonaItem, updatePersonaMemory, getPersonaCustomization } from '../services/personaService';
import { useAuth } from '../context/AuthContext';

const { width, height } = Dimensions.get('window');

interface PersonaDetailModalProps {
  visible: boolean;
  persona: PersonaItem | null;
  onClose: () => void;
  onInitiateChat: (persona: PersonaItem) => void;
  onDelete?: (id: string, name: string) => void;
}

// Minimalist Clean SVG Icons
function CloseIcon({ size = 20, color = '#FFFFFF' }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path d="M18 6L6 18M6 6l12 12" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </Svg>
  );
}

function BrainIcon({ size = 15, color = '#F43F5E' }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M9.5 2A2.5 2.5 0 0 0 7 4.5V5A3 3 0 0 0 4 8v1a3 3 0 0 0-1 2.25c0 1.25.75 2.3 1.83 2.75A3 3 0 0 0 4 16v1a3 3 0 0 0 3 3h.5A2.5 2.5 0 0 0 10 22h.5a2.5 2.5 0 0 0 2.5-2.5V19a2.5 2.5 0 0 0-2.5-2.5H10v-3h1.5A2.5 2.5 0 0 0 14 11V8.5A2.5 2.5 0 0 0 11.5 6H10V4.5A2.5 2.5 0 0 0 7.5 2h2z"
        stroke={color}
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <Path
        d="M14.5 2A2.5 2.5 0 0 1 17 4.5V5a3 3 0 0 1 3 3v1a3 3 0 0 1 1 2.25c0 1.25-.75 2.3-1.83 2.75A3 3 0 0 1 20 16v1a3 3 0 0 1-3 3h-.5A2.5 2.5 0 0 1 14 22h-.5a2.5 2.5 0 0 1-2.5-2.5V19a2.5 2.5 0 0 1 2.5-2.5H14v-3h-1.5A2.5 2.5 0 0 1 10 11V8.5A2.5 2.5 0 0 1 12.5 6H14V4.5A2.5 2.5 0 0 1 16.5 2h-2z"
        stroke={color}
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

function DialogueIcon({ size = 15, color = '#F43F5E' }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"
        stroke={color}
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

function EditIcon({ size = 14, color = '#F43F5E' }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"
        stroke={color}
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <Path
        d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"
        stroke={color}
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

function CheckIcon({ size = 14, color = '#10B981' }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path d="M20 6L9 17l-5-5" stroke={color} strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </Svg>
  );
}

function ShieldLockIcon({ size = 12, color = '#D4D4D8' }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"
        stroke={color}
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <Circle cx="12" cy="11" r="1.5" fill={color} />
      <Path d="M12 12.5V15" stroke={color} strokeWidth="1.8" strokeLinecap="round" />
    </Svg>
  );
}

function GlobeIcon({ size = 12, color = '#D4D4D8' }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Circle cx="12" cy="12" r="10" stroke={color} strokeWidth="2" />
      <Path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z" stroke={color} strokeWidth="1.8" />
    </Svg>
  );
}

function TrashIcon({ size = 16, color = '#EF4444' }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" stroke={color} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      <Path d="M10 11v6M14 11v6" stroke={color} strokeWidth="1.8" strokeLinecap="round" />
    </Svg>
  );
}

function MessageIcon({ size = 16, color = '#FFFFFF' }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" fill={color} />
    </Svg>
  );
}

function ShareIcon({ size = 17, color = '#FFFFFF' }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M22 2L11 13"
        stroke={color}
        strokeWidth="1.9"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <Path
        d="M22 2L15 22L11 13L2 9L22 2Z"
        stroke={color}
        strokeWidth="1.9"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

function FlagIcon({ size = 16, color = '#FFFFFF' }: { size?: number; color?: string }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" fill="none">
      <Path
        d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1v19"
        stroke={color}
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </Svg>
  );
}

function formatDate(isoString?: string): string {
  if (!isoString) return 'Active';
  try {
    const d = new Date(isoString);
    return d.toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    });
  } catch {
    return 'Active';
  }
}

export default function PersonaDetailModal({
  visible,
  persona,
  onClose,
  onInitiateChat,
  onDelete,
}: PersonaDetailModalProps) {
  const { user } = useAuth();
  const [activePersona, setActivePersona] = useState<PersonaItem | null>(persona);
  const [modalVisible, setModalVisible] = useState<boolean>(visible);
  const slideAnim = useRef(new Animated.Value(width)).current;
  const [isEditing, setIsEditing] = useState<boolean>(false);
  const [greetingText, setGreetingText] = useState<string>('');
  const [memoryText, setMemoryText] = useState<string>('');
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [reportModalVisible, setReportModalVisible] = useState<boolean>(false);

  const handleOpenReport = () => {
    setReportModalVisible(true);
  };

  // iOS-style Horizontal Screen Slide Transition Controller
  useEffect(() => {
    if (visible) {
      setModalVisible(true);
      slideAnim.setValue(width);
      Animated.timing(slideAnim, {
        toValue: 0,
        duration: 360,
        easing: Easing.bezier(0.25, 0.1, 0.25, 1),
        useNativeDriver: true,
      }).start();
    } else if (modalVisible) {
      Animated.timing(slideAnim, {
        toValue: width,
        duration: 300,
        easing: Easing.bezier(0.25, 0.1, 0.25, 1),
        useNativeDriver: true,
      }).start(() => {
        setModalVisible(false);
      });
    }
  }, [visible]);

  const handleDismiss = () => {
    Animated.timing(slideAnim, {
      toValue: width,
      duration: 300,
      easing: Easing.bezier(0.25, 0.1, 0.25, 1),
      useNativeDriver: true,
    }).start(() => {
      onClose();
    });
  };

  useEffect(() => {
    if (persona) {
      let isMounted = true;
      getPersonaCustomization(persona.id, user?.id).then((custom) => {
        if (!isMounted) return;
        const merged = custom ? { ...persona, ...custom } : persona;
        setActivePersona(merged);
        setGreetingText(merged.greeting || '');
        setMemoryText(merged.memory_prompt || '');
      });
      setIsEditing(false);
      return () => {
        isMounted = false;
      };
    }
  }, [persona?.id, visible, user?.id]);

  if (!visible && !modalVisible) return null;
  if (!activePersona) return null;

  const borderColor = activePersona.border_color || '#F43F5E';
  const isPrivate = activePersona.visibility === 'private';
  const createdDate = formatDate(activePersona.created_at);

  const handleShare = async () => {
    try {
      const shareUrl = `https://closi.online/p/${activePersona.id}`;
      const intro = activePersona.tagline || activePersona.greeting || 'Meet my AI companion on Closi!';
      await Share.share({
        title: `Chat with ${activePersona.name}`,
        message: `Chat with ${activePersona.name} on Closi AI!\n\n"${intro}"\n\n${shareUrl}`,
      });
    } catch (err) {
      console.warn('[Share] Error sharing persona:', err);
    }
  };

  const handleSaveMemory = async (andStartChat: boolean = false) => {
    if (!activePersona) return;
    setIsSaving(true);
    try {
      const updated = await updatePersonaMemory(
        activePersona.id,
        {
          greeting: greetingText.trim(),
          memory_prompt: memoryText.trim(),
        },
        user?.id
      );
      if (updated) {
        setActivePersona(updated);
        setIsEditing(false);
        if (andStartChat) {
          onClose();
          setTimeout(() => {
            onInitiateChat(updated);
          }, 150);
        }
      }
    } catch (e) {
      console.warn('[PersonaDetailModal] Error updating memory:', e);
    } finally {
      setIsSaving(false);
    }
  };

  const handleStartChat = () => {
    onInitiateChat(activePersona);
  };

  const backdropOpacity = slideAnim.interpolate({
    inputRange: [0, width],
    outputRange: [0.65, 0],
    extrapolate: 'clamp',
  });

  return (
    <>
      <Modal
        visible={modalVisible}
        transparent={true}
        animationType="none"
        statusBarTranslucent={true}
        onRequestClose={handleDismiss}
      >
      <View style={styles.modalRoot}>
        {/* iOS Dimming Backdrop over previous screen */}
        <Animated.View
          style={[
            StyleSheet.absoluteFill,
            { backgroundColor: '#000000', opacity: backdropOpacity },
          ]}
          pointerEvents="none"
        />

        {/* Smooth iOS Horizontal Sliding Screen */}
        <Animated.View style={[styles.slideContainer, { transform: [{ translateX: slideAnim }] }]}>
        <View style={styles.container}>
          <ScrollView
            style={styles.scrollBody}
            contentContainerStyle={styles.scrollContent}
            showsVerticalScrollIndicator={false}
            keyboardShouldPersistTaps="handled"
          >
            {/* Widescreen Hero Section - Photo Widely Covers Screen Width with Dark Low-Opacity Vignette */}
            <View style={styles.heroFrame}>
              {/* Edge-to-edge Wide Photo */}
              {activePersona.image_url ? (
                <Image
                  source={{ uri: activePersona.image_url }}
                  style={styles.widescreenImage}
                  resizeMode="cover"
                  fadeDuration={0}
                />
              ) : (
                <View style={[styles.fallbackHeroFrame, { backgroundColor: '#14141E' }]}>
                  <Text style={[styles.fallbackInitial, { color: borderColor }]}>
                    {activePersona.name ? activePersona.name.charAt(0).toUpperCase() : 'A'}
                  </Text>
                </View>
              )}

              {/* Dark Low-Opacity Overlay - Dark colors with low opacity over photo */}
              <View style={styles.darkTintOverlay} />

              {/* Cinematic Gradient Vignettes: Deep top & bottom dark fades */}
              <Svg height="100%" width="100%" style={StyleSheet.absoluteFill}>
                <Defs>
                  <LinearGradient id="heroTopVignette" x1="0" y1="0" x2="0" y2="0.38">
                    <Stop offset="0" stopColor="#000000" stopOpacity="0.82" />
                    <Stop offset="1" stopColor="#000000" stopOpacity="0" />
                  </LinearGradient>
                  <LinearGradient id="heroBottomVignette" x1="0" y1="0.45" x2="0" y2="1">
                    <Stop offset="0" stopColor="#000000" stopOpacity="0" />
                    <Stop offset="0.65" stopColor="#07070A" stopOpacity="0.85" />
                    <Stop offset="1" stopColor="#07070A" stopOpacity="1" />
                  </LinearGradient>
                </Defs>
                <Rect x="0" y="0" width="100%" height="100%" fill="url(#heroTopVignette)" />
                <Rect x="0" y="0" width="100%" height="100%" fill="url(#heroBottomVignette)" />
              </Svg>

              {/* Top Bar Floating Controls */}
              <View style={styles.floatingTopBar}>
                <TouchableOpacity
                  style={styles.glassCircleBtn}
                  onPress={handleDismiss}
                  activeOpacity={0.7}
                  hitSlop={{ top: 12, bottom: 12, left: 12, right: 12 }}
                  accessibilityLabel="Close persona profile"
                >
                  <CloseIcon size={18} color="#FFFFFF" />
                </TouchableOpacity>

              <View style={styles.topBarRight}>
                <TouchableOpacity
                  style={styles.glassCircleBtn}
                  onPress={() => setIsEditing(!isEditing)}
                  activeOpacity={0.7}
                  hitSlop={{ top: 10, bottom: 10, left: 10, right: 10 }}
                  accessibilityLabel="Edit memory"
                >
                  <EditIcon size={16} color={isEditing ? borderColor : '#FFFFFF'} />
                </TouchableOpacity>

                <TouchableOpacity
                  style={styles.glassCircleBtn}
                  onPress={handleShare}
                  activeOpacity={0.7}
                  accessibilityLabel="Share persona"
                >
                  <ShareIcon size={17} color="#FFFFFF" />
                </TouchableOpacity>

                <TouchableOpacity
                  style={styles.glassCircleBtn}
                  onPress={handleOpenReport}
                  activeOpacity={0.7}
                  accessibilityLabel="Report persona"
                >
                  <FlagIcon size={16} color="#FFFFFF" />
                </TouchableOpacity>

                {onDelete ? (
                  <TouchableOpacity
                    style={[styles.glassCircleBtn, styles.deleteCircleBtn]}
                    onPress={() => {
                      onClose();
                      setTimeout(() => {
                        onDelete(activePersona.id, activePersona.name);
                      }, 150);
                    }}
                    activeOpacity={0.7}
                    accessibilityLabel="Delete persona"
                  >
                    <TrashIcon size={17} color="#EF4444" />
                  </TouchableOpacity>
                ) : null}
              </View>
            </View>

            {/* Bottom Info Floating over the Photo */}
            <View style={styles.heroBottomMeta}>
              {/* Persona Title in Bold Display Typography */}
              <Text style={styles.heroName} numberOfLines={1}>
                {activePersona.name}{activePersona.age ? `, ${activePersona.age}` : ''}
              </Text>

              {/* Persona Tagline */}
              {activePersona.tagline ? (
                <Text style={styles.heroTagline} numberOfLines={2}>
                  {activePersona.tagline}
                </Text>
              ) : null}
            </View>
          </View>

          {/* Metadata Chips Row */}
          <View style={styles.badgesRow}>
            {activePersona.age ? (
              <View style={[styles.badge, { backgroundColor: 'rgba(255, 255, 255, 0.08)', borderColor: 'rgba(255, 255, 255, 0.2)' }]}>
                <Text style={[styles.badgeText, { color: '#E4E4E7' }]}>
                  {activePersona.age} yrs
                </Text>
              </View>
            ) : null}

            {/* Visibility Badge */}
            <View
              style={[
                styles.badge,
                {
                  backgroundColor: 'rgba(255, 255, 255, 0.08)',
                  borderColor: 'rgba(255, 255, 255, 0.18)',
                },
              ]}
            >
              {isPrivate ? <ShieldLockIcon size={11} color="#D4D4D8" /> : <GlobeIcon size={11} color="#D4D4D8" />}
              <Text style={[styles.badgeText, { color: '#E4E4E7' }]}>
                {isPrivate ? 'Private' : 'Community'}
              </Text>
            </View>

            {/* Creator Badge */}
            <View style={styles.neutralBadge}>
              <Text style={styles.neutralBadgeText}>
                {activePersona.creator_name || 'Created by you'}
              </Text>
            </View>

            {/* Date Badge */}
            <View style={styles.neutralBadge}>
              <Text style={styles.neutralBadgeText}>{createdDate}</Text>
            </View>
          </View>

          {/* Section: Opening Dialogue / First Message */}
          <View style={styles.sectionCard}>
            <View style={styles.sectionHeaderRow}>
              <View style={styles.sectionHeader}>
                <DialogueIcon size={15} color={borderColor} />
                <Text style={styles.sectionLabel}>FIRST MESSAGE / SCRIPT</Text>
              </View>
              {!isEditing ? (
                <TouchableOpacity
                  style={styles.editPencilBtn}
                  onPress={() => setIsEditing(true)}
                  activeOpacity={0.7}
                  hitSlop={{ top: 12, bottom: 12, left: 12, right: 12 }}
                >
                  <EditIcon size={13} color={borderColor} />
                  <Text style={[styles.editPencilText, { color: borderColor }]}>Edit</Text>
                </TouchableOpacity>
              ) : null}
            </View>

            {isEditing ? (
              <View style={styles.editInputBox}>
                <TextInput
                  style={styles.textInputArea}
                  value={greetingText}
                  onChangeText={setGreetingText}
                  placeholder="Enter persona's opening dialogue script..."
                  placeholderTextColor="#6B7280"
                  multiline
                  numberOfLines={3}
                />
              </View>
            ) : (
              <View style={[styles.dialogueBox, { borderLeftColor: borderColor }]}>
                {activePersona.greeting ? (
                  <MarkdownText content={activePersona.greeting} style={styles.dialogueText} />
                ) : (
                  <Text style={styles.emptyFieldText}>No greeting message provided.</Text>
                )}
              </View>
            )}
          </View>

          {/* Section: Core Memory Profile & Mind */}
          <View style={styles.sectionCard}>
            <View style={styles.sectionHeaderRow}>
              <View style={styles.sectionHeader}>
                <BrainIcon size={15} color={borderColor} />
                <Text style={styles.sectionLabel}>PERSONALITY AND STORY</Text>
              </View>
              {!isEditing ? (
                <TouchableOpacity
                  style={styles.editPencilBtn}
                  onPress={() => setIsEditing(true)}
                  activeOpacity={0.7}
                  hitSlop={{ top: 12, bottom: 12, left: 12, right: 12 }}
                >
                  <EditIcon size={13} color={borderColor} />
                  <Text style={[styles.editPencilText, { color: borderColor }]}>Edit</Text>
                </TouchableOpacity>
              ) : null}
            </View>

            {isEditing ? (
              <View style={styles.editInputBox}>
                <TextInput
                  style={[styles.textInputArea, { minHeight: 110 }]}
                  value={memoryText}
                  onChangeText={setMemoryText}
                  placeholder="Describe backstory, mannerisms, personal history, and memory profile..."
                  placeholderTextColor="#6B7280"
                  multiline
                  numberOfLines={5}
                />
                <Text style={styles.memorySubHint}>
                  This backstory and mannerism profile defines how your companion speaks and remembers.
                </Text>
              </View>
            ) : (
              <View style={[styles.memoryBox, { borderLeftColor: borderColor }]}>
                {activePersona.memory_prompt ? (
                  <Text style={styles.memoryText}>{activePersona.memory_prompt}</Text>
                ) : (
                  <Text style={styles.emptyFieldText}>No backstory added yet.</Text>
                )}
              </View>
            )}
          </View>

          {/* Inline Edit Action Buttons */}
          {isEditing ? (
            <View style={styles.editActionRow}>
              <TouchableOpacity
                style={styles.cancelBtn}
                onPress={() => {
                  setGreetingText(activePersona.greeting || '');
                  setMemoryText(activePersona.memory_prompt || '');
                  setIsEditing(false);
                }}
                disabled={isSaving}
                activeOpacity={0.7}
              >
                <Text style={styles.cancelBtnText}>Cancel</Text>
              </TouchableOpacity>

              <TouchableOpacity
                style={styles.saveBtn}
                onPress={() => handleSaveMemory(false)}
                disabled={isSaving}
                activeOpacity={0.8}
              >
                {isSaving ? (
                  <ActivityIndicator size="small" color="#0A0A0C" />
                ) : (
                  <>
                    <CheckIcon size={14} color="#0A0A0C" />
                    <Text style={styles.saveBtnText}>Save Memory</Text>
                  </>
                )}
              </TouchableOpacity>
            </View>
          ) : null}

          {/* Section: Simple Details Card */}
          <View style={styles.specsCard}>
            <Text style={styles.specsTitle}>ABOUT THIS COMPANION</Text>
            <View style={styles.specRow}>
              <Text style={styles.specKey}>Who can chat</Text>
              <Text style={styles.specValue}>
                {isPrivate ? 'Only You (Private)' : 'Community Shared'}
              </Text>
            </View>
            <View style={styles.specDivider} />
            <View style={styles.specRow}>
              <Text style={styles.specKey}>Mind & Backstory</Text>
              <Text style={styles.specValue}>Adaptive Companion Memory</Text>
            </View>
            <View style={styles.specDivider} />
            <View style={styles.specRow}>
              <Text style={styles.specKey}>Date Created</Text>
              <Text style={styles.specValue}>{createdDate}</Text>
            </View>
          </View>

          {/* Section: Report this AI Companion (Google Play AI Content Policy) */}
          <TouchableOpacity
            style={styles.reportCompanionFooterBtn}
            onPress={handleOpenReport}
            activeOpacity={0.7}
          >
            <FlagIcon size={14} color="#A1A1AA" />
            <Text style={styles.reportCompanionFooterText}>Report this AI Companion</Text>
          </TouchableOpacity>
        </ScrollView>

        {/* Bottom Floating Action Bar */}
        <SafeAreaView edges={['bottom']} style={styles.bottomSafeArea}>
          <View style={styles.actionBar}>
            <TouchableOpacity
              style={[styles.chatActionBtn, { backgroundColor: borderColor }]}
              onPress={() => {
                if (isEditing) {
                  handleSaveMemory(true);
                } else {
                  handleStartChat();
                }
              }}
              disabled={isSaving}
              activeOpacity={0.85}
            >
              {isSaving ? (
                <ActivityIndicator size="small" color="#FFFFFF" />
              ) : (
                <>
                  <MessageIcon size={16} color="#FFFFFF" />
                  <Text style={styles.chatActionBtnText}>
                    {isEditing ? `Save & Chat with ${activePersona.name}` : `Chat with ${activePersona.name}`}
                  </Text>
                </>
              )}
            </TouchableOpacity>
          </View>
        </SafeAreaView>
      </View>
    </Animated.View>
  </View>
</Modal>

      {/* In-App Report Content Modal - Rendered outside to prevent Android modal collision */}
      <ReportContentModal
        visible={reportModalVisible}
        target={
          activePersona
            ? {
                contentType: 'persona',
                contentId: activePersona.id,
                personaId: activePersona.id,
                personaName: activePersona.name,
                reportedText: activePersona.greeting,
              }
            : null
        }
        userId={user?.id}
        userEmail={user?.email}
        token={user?.token}
        onClose={() => setReportModalVisible(false)}
      />
    </>
  );
}

const styles = StyleSheet.create({
  modalRoot: {
    flex: 1,
    backgroundColor: 'transparent',
  },
  slideContainer: {
    flex: 1,
    width: '100%',
    height: '100%',
    backgroundColor: '#171717',
  },
  container: {
    flex: 1,
    backgroundColor: '#171717',
  },
  scrollBody: {
    flex: 1,
  },
  scrollContent: {
    paddingBottom: 40,
    gap: 18,
  },
  heroFrame: {
    width: '100%',
    height: 380,
    position: 'relative',
    backgroundColor: '#171717',
    justifyContent: 'space-between',
  },
  widescreenImage: {
    position: 'absolute',
    top: 0,
    left: 0,
    width: '100%',
    height: '100%',
  },
  fallbackHeroFrame: {
    position: 'absolute',
    top: 0,
    left: 0,
    width: '100%',
    height: '100%',
    alignItems: 'center',
    justifyContent: 'center',
  },
  fallbackInitial: {
    fontFamily: 'ChangaOne-Regular',
    fontSize: 84,
  },
  darkTintOverlay: {
    ...StyleSheet.absoluteFill,
    backgroundColor: 'rgba(0, 0, 0, 0.42)',
  },
  floatingTopBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 18,
    paddingTop: Platform.OS === 'android' ? 40 : 50,
    zIndex: 10,
  },
  topBarRight: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  glassCircleBtn: {
    width: 38,
    height: 38,
    borderRadius: 19,
    backgroundColor: 'rgba(0, 0, 0, 0.55)',
    borderWidth: 1,
    borderColor: 'rgba(255, 255, 255, 0.16)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  deleteCircleBtn: {
    borderColor: 'rgba(239, 68, 68, 0.35)',
    backgroundColor: 'rgba(239, 68, 68, 0.12)',
  },
  heroBottomMeta: {
    paddingHorizontal: 20,
    paddingBottom: 16,
    zIndex: 10,
    gap: 6,
  },
  heroName: {
    fontFamily: 'ChangaOne-Regular',
    fontSize: 32,
    color: '#FFFFFF',
    letterSpacing: 0.4,
    textShadowColor: 'rgba(0, 0, 0, 0.85)',
    textShadowOffset: { width: 0, height: 2 },
    textShadowRadius: 8,
  },
  heroTagline: {
    fontSize: 13,
    color: '#D4D4D8',
    lineHeight: 18,
    opacity: 0.9,
  },
  primaryActionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingHorizontal: 20,
    marginTop: -4,
  },
  startChatPrimaryBtn: {
    flex: 1,
    borderRadius: 12,
    paddingVertical: 14,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
  },
  startChatBtnText: {
    color: '#FFFFFF',
    fontSize: 15,
    fontWeight: '700',
    letterSpacing: 0.2,
  },
  editMindSecondaryBtn: {
    paddingHorizontal: 18,
    paddingVertical: 14,
    borderRadius: 12,
    backgroundColor: 'rgba(255, 255, 255, 0.08)',
    borderWidth: 1,
    borderColor: 'rgba(255, 255, 255, 0.16)',
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
  },
  editMindBtnText: {
    color: '#FFFFFF',
    fontSize: 14,
    fontWeight: '600',
  },
  badgesRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    paddingHorizontal: 20,
    flexWrap: 'wrap',
  },
  badge: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 5,
    paddingHorizontal: 9,
    paddingVertical: 4,
    borderRadius: 9,
    borderWidth: 1,
  },
  badgeText: {
    fontSize: 11,
    fontWeight: '700',
    textTransform: 'uppercase',
    letterSpacing: 0.3,
  },
  neutralBadge: {
    paddingHorizontal: 9,
    paddingVertical: 4,
    borderRadius: 9,
    backgroundColor: '#121218',
    borderWidth: 1,
    borderColor: '#22222E',
  },
  neutralBadgeText: {
    fontSize: 11,
    fontWeight: '600',
    color: '#9CA3AF',
  },
  sectionCard: {
    backgroundColor: '#0D0D14',
    borderRadius: 18,
    borderWidth: 1,
    borderColor: '#1F1F2C',
    padding: 16,
    marginHorizontal: 20,
  },
  sectionHeaderRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 12,
  },
  sectionHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  sectionLabel: {
    fontSize: 11,
    fontWeight: '700',
    color: '#9CA3AF',
    letterSpacing: 0.6,
  },
  editPencilBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 6,
    backgroundColor: '#161622',
  },
  editPencilText: {
    fontSize: 11,
    fontWeight: '700',
    color: '#D4D4D8',
  },
  dialogueBox: {
    backgroundColor: '#14141E',
    borderRadius: 12,
    borderLeftWidth: 3.5,
    borderLeftColor: '#F43F5E',
    padding: 14,
  },
  dialogueText: {
    fontSize: 14,
    color: '#E4E4E7',
    lineHeight: 22,
  },
  emptyFieldText: {
    fontSize: 13,
    color: '#6B7280',
    fontStyle: 'italic',
  },
  editInputBox: {
    gap: 8,
  },
  textInputArea: {
    backgroundColor: '#14141E',
    borderWidth: 1,
    borderColor: '#2D2D3E',
    borderRadius: 12,
    padding: 12,
    color: '#FFFFFF',
    fontSize: 14,
    textAlignVertical: 'top',
  },
  memoryBox: {
    backgroundColor: '#14141E',
    borderRadius: 12,
    borderLeftWidth: 3.5,
    borderLeftColor: '#F43F5E',
    padding: 14,
  },
  memoryText: {
    fontSize: 13,
    color: '#D4D4D8',
    lineHeight: 20,
  },
  memorySubHint: {
    fontSize: 11,
    color: '#6B7280',
  },
  editActionRow: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    gap: 12,
    paddingHorizontal: 20,
  },
  cancelBtn: {
    paddingHorizontal: 16,
    paddingVertical: 10,
    borderRadius: 10,
    backgroundColor: '#1C1C26',
  },
  cancelBtnText: {
    color: '#9CA3AF',
    fontSize: 13,
    fontWeight: '600',
  },
  saveBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: 18,
    paddingVertical: 10,
    borderRadius: 10,
    backgroundColor: '#FFFFFF',
  },
  saveBtnText: {
    color: '#0A0A0C',
    fontSize: 13,
    fontWeight: '700',
  },
  specsCard: {
    backgroundColor: '#0D0D14',
    borderRadius: 18,
    borderWidth: 1,
    borderColor: '#1F1F2C',
    padding: 16,
    marginHorizontal: 20,
    gap: 12,
  },
  specsTitle: {
    fontSize: 11,
    fontWeight: '700',
    color: '#9CA3AF',
    letterSpacing: 0.6,
  },
  specRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  specKey: {
    fontSize: 13,
    color: '#71717A',
  },
  specValue: {
    fontSize: 13,
    fontWeight: '600',
    color: '#E4E4E7',
  },
  specDivider: {
    height: 1,
    backgroundColor: '#1A1A24',
  },
  bottomSafeArea: {
    backgroundColor: '#171717',
    borderTopWidth: 1,
    borderTopColor: '#262628',
  },
  actionBar: {
    paddingHorizontal: 20,
    paddingVertical: 10,
  },
  chatActionBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    paddingVertical: 14,
    borderRadius: 14,
  },
  chatActionBtnText: {
    color: '#FFFFFF',
    fontSize: 15,
    fontWeight: '700',
    letterSpacing: 0.3,
  },
  reportCompanionFooterBtn: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    paddingVertical: 14,
    marginHorizontal: 18,
    borderRadius: 12,
    backgroundColor: '#14141A',
    borderWidth: 1,
    borderColor: '#26262B',
  },
  reportCompanionFooterText: {
    fontSize: 13,
    fontWeight: '600',
    color: '#A1A1AA',
  },
});
