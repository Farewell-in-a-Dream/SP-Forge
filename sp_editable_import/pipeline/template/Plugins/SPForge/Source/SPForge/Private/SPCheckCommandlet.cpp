#include "SPCheckCommandlet.h"
#include "SPSettings.h"
#include "Engine/Texture2D.h"
#include "GameFramework/SaveGame.h"
#include "Kismet/GameplayStatics.h"
#include "Misc/PackageName.h"
#include "Engine/SkinnedAssetCommon.h"
#include "UObject/Package.h"
#include "SkeletalMeshEditorSubsystem.h"
#include "AssetCompilingManager.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Widgets/SOverlay.h"
#include "Animation/AnimInstance.h"
#include "Engine/World.h"
#include "Engine/LatentActionManager.h"
#include "UObject/UObjectGlobals.h"
#include "Engine/GameInstance.h"
#include "Engine/LocalPlayer.h"
#include "Engine/SkeletalMesh.h"
#include "Blueprint/UserWidget.h"
#include "Blueprint/WidgetTree.h"
#include "Animation/AnimBlueprintGeneratedClass.h"
#include "Animation/AnimCurveTypes.h"
#include "Animation/AnimNode_LinkedAnimGraph.h"
#include "Animation/AttributesRuntime.h"
#include "BonePose.h"
#include "Components/Button.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Blueprint/WidgetLayoutLibrary.h"
#include "Components/Border.h"
#include "Components/TextBlock.h"
#include "Components/SkeletalMeshComponent.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/Pawn.h"
#include "Animation/SkeletalMeshActor.h"
#include "UObject/UnrealType.h"
#include "Kismet/KismetSystemLibrary.h"
#include "Framework/Application/SlateApplication.h"
#include "Misc/MemStack.h"
#include "Modules/ModuleManager.h"
#include "Interfaces/ISlateNullRendererModule.h"
#include "Widgets/SWidget.h"

USPCheckCommandlet::USPCheckCommandlet()
{
    IsEditor=true;IsServer=false;IsClient=false;LogToConsole=true;ShowErrorCount=true;
}
#define SP_REQUIRE(Test,Info) do{ if(!(Test)){UE_LOG(LogTemp,Error,TEXT("SP_VERIFY FAILED: %s"),TEXT(Info));return 1;}else{UE_LOG(LogTemp,Display,TEXT("SP_VERIFY PASS: %s"),TEXT(Info));} }while(false)
int32 USPCheckCommandlet::Main(const FString& Params)
{
    auto& Config=SPSettings(); if(!Config.Load())return 4;
    const auto& First=Config.LocalFirst();const int32 Part=First.Slots[0];
    const bool HasOutfits=Config.Controls.ContainsByPredicate([](const FSPControl& C){return C.Outfit();});
    const FKey PanelKey(*SPPhysical(Config.PanelKey));
    USkeletalMesh* Mesh=LoadObject<USkeletalMesh>(nullptr,*(Config.Mesh+TEXT(".")+FPackageName::GetShortName(Config.Mesh)));
    const FString PanelPath=Config.Widget+TEXT(".WBP_Cloak_C");
    SP_REQUIRE(Mesh,"skeletal mesh loads independently");
    SP_REQUIRE(!FindObject<UClass>(nullptr,*PanelPath),"loading the mesh does not preload the panel");
    auto* Host=Cast<UAnimBlueprintGeneratedClass>(Mesh->GetPostProcessAnimBlueprint().Get());
    const bool Lite=FParse::Param(*Params,TEXT("Lite"));
    const bool PassThrough=Lite || Config.Post.IsEmpty();
    SP_REQUIRE(Host && Host->GetName()==(Lite?TEXT("ABP_CloakLite_C"):TEXT("ABP_CloakHost_C")) && Host->IsFunctionImplementedInScript(TEXT("BlueprintUpdateAnimation")),"mesh -> host + event");
    SP_REQUIRE(Host->GetTargetSkeleton()==Mesh->GetSkeleton(),"host uses the mesh skeleton");
    if(PassThrough){
        SP_REQUIRE(Host->GetLinkedAnimGraphNodeProperties().IsEmpty(),"passthrough only");
    }else{
        SP_REQUIRE(Host->GetLinkedAnimGraphNodeProperties().Num()==1,"one linked animation graph");
        auto* LinkNode=Host->GetLinkedAnimGraphNodeProperties()[0]->ContainerPtrToValuePtr<FAnimNode_LinkedAnimGraph>(Host->GetDefaultObject());
        SP_REQUIRE(LinkNode && LinkNode->InstanceClass && LinkNode->InstanceClass->GetPathName()==(Config.Post+TEXT(".")+FPackageName::GetShortName(Config.Post)+TEXT("_C")) && LinkNode->InputPoses.Num()==1,"original class reference + input pose");
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY linked pose %s"),*LinkNode->InputPoseNames[0].ToString());
    }
    // Exercise five actual component LODs in a transient test. Never save the test reductions.
    const bool TestFive = FParse::Param(*Params,TEXT("TestFive"));
    if(TestFive){
        SP_REQUIRE(USkeletalMeshEditorSubsystem::RegenerateLOD(Mesh,Config.LODs,false,false),"transient test LODs");
        FAssetCompilingManager::Get().FinishAllCompilation();
    }
    UWorld::InitializationValues Init;
    Init.AllowAudioPlayback(false).CreatePhysicsScene(true).CreateNavigation(false).CreateAISystem(false).RequiresHitProxies(false).ShouldSimulatePhysics(false).SetTransactional(false);
    UWorld* W=UWorld::CreateWorld(EWorldType::Game,false,NAME_None,nullptr,true,ERHIFeatureLevel::Num,&Init);
    SP_REQUIRE(W,"test world");
    FWorldContext& Context=GEngine->CreateNewWorldContext(EWorldType::Game);
    Context.SetCurrentWorld(W);
    UGameInstance* Instance=NewObject<UGameInstance>(GEngine);
    Context.OwningGameInstance=Instance;
    W->SetGameInstance(Instance);
    APlayerController* PC=W->SpawnActor<APlayerController>();
    SP_REQUIRE(PC,"local controller");
    ULocalPlayer* Player=NewObject<ULocalPlayer>(GEngine);
    Player->PlayerController=PC;PC->Player=Player;
    W->AddController(PC);
    UE_LOG(LogTemp,Display,TEXT("SP_VERIFY owner local=%d lookup=%d players=%d"),PC->IsLocalPlayerController(),Player->GetPlayerController(W)==PC,W->GetNumPlayerControllers());
    USPProbeInput* SimInput=NewObject<USPProbeInput>(PC);
    PC->PlayerInput=SimInput;
    PC->bShowMouseCursor=false;
    AActor* Owner=W->SpawnActor<APawn>();
    auto* Target=NewObject<USkeletalMeshComponent>(Owner);
    Target->SetSkeletalMeshAsset(Mesh);
    SP_REQUIRE(Target->GetMaterialIndex(*First.FirstSlot)==Part && Target->GetNumLODs()==(TestFive?Config.LODs:1),"first control slot and component LOD count");
    if (!FSlateApplication::IsInitialized()) {
        FSlateApplication::Create();
    }
    if (!FSlateApplication::Get().GetRenderer()) {
        auto Renderer=FModuleManager::LoadModuleChecked<ISlateNullRendererModule>("SlateNullRenderer").CreateSlateNullRenderer();
        FSlateApplication::Get().InitializeRenderer(Renderer);
    }
    FEditorScriptExecutionGuard AllowScripts;
    auto* Viewport=NewObject<UGameViewportClient>(GEngine);
    Context.GameViewport=Viewport;
    Player->ViewportClient=Viewport;
    TSharedRef<SOverlay> Overlay=SNew(SOverlay);
    Viewport->SetViewportOverlayWidget(nullptr,Overlay);
    Target->SetAnimationMode(EAnimationMode::AnimationSingleNode);
    Owner->SetRootComponent(Target);
    Target->RegisterComponent();Target->SetLastRenderTime(W->GetTimeSeconds());
    // This preview already exists when the first widget is opened. It never ticks again.
    auto* StillOwner=W->SpawnActor<APawn>();
    auto* Still=NewObject<USkeletalMeshComponent>(StillOwner);
    Still->SetSkeletalMeshAsset(Mesh);Still->SetAnimationMode(EAnimationMode::AnimationSingleNode);
    if(HasOutfits)Still->SetDisablePostProcessBlueprint(true);
    StillOwner->SetRootComponent(Still);Still->RegisterComponent();
    if(!HasOutfits){Still->TickAnimation(1.f/60.f,false);Still->RefreshBoneTransforms();}
    Still->SetDisablePostProcessBlueprint(true);Still->SetComponentTickEnabled(false);
    UMaterialInstanceDynamic* StillMat=nullptr;
    if(!HasOutfits && !First.Palette()){
        for(int L=0;L<Still->GetNumLODs();++L)Still->ShowMaterialSection(Part,Part,false,L);
        auto* Source=Config.Mirrors.FindByPredicate([&](const auto& P){return P.Key==Part;});
        SP_REQUIRE(Source,"toggle has original material");StillMat=Still->CreateDynamicMaterialInstance(Source->Value);
        SP_REQUIRE(StillMat && !Still->IsMaterialSectionShown(Part,0),"pre-existing preview disabled, custom section masked");
    }
    auto* Anim=Target->GetPostProcessInstance();
    SP_REQUIRE(Anim && Anim->GetClass()==Host,"registered mesh instantiated post process");
    auto* ViewProp=FindFProperty<FObjectPropertyBase>(Host,TEXT("SPView"));
    SP_REQUIRE(ViewProp,"host has panel field");
    auto View=[&](){return Cast<UUserWidget>(ViewProp->GetObjectPropertyValue_InContainer(Anim));};
    auto Update=[&](){Target->TickAnimation(1.f/60.f,false);Target->RefreshBoneTransforms();};
    // The editor stand-in for the native graph forwards its input too. Exercise
    // both paths, including the additional linked graph on body meshes.
    auto CheckBindings=[&]()->int{
        SP_REQUIRE(Anim->GetLinkedInputPoseNode() && Target->ShouldEvaluatePostProcessInstance() && Anim->ParallelCanEvaluate(Mesh),
                   "post process receives the component pose");
        FMemMark Mark(FMemStack::Get());
        const FBoneContainer& Bones=Anim->GetRequiredBones();
        FCompactPose Pose;
        Pose.ResetToRefPose(Bones);
        const FCompactPoseBoneIndex Root(0);
        Pose[Root].AddToTranslation(FVector(7.0,3.0,1.0));
        const FTransform Input=Pose[Root];
        SP_REQUIRE(Pose.GetNumBones()>1,"test pose has a non-root bone");
        const FCompactPoseBoneIndex Child(Pose.GetNumBones()/2);
        Pose[Child].AddToTranslation(FVector(0.6,-2.0,1.2));
        const FTransform ChildInput=Pose[Child];
        FBlendedHeapCurve Curve;
        Curve.InitFrom(Bones);
        UE::Anim::FHeapAttributeContainer Attributes;
        TArray<FTransform> BoneTransforms;
        FVector RootTranslation=FVector::ZeroVector;
        Target->EvaluatePostProcessMeshInstance(BoneTransforms,Pose,Curve,Mesh,RootTranslation,Attributes);
        SP_REQUIRE(Pose[Root].Equals(Input) && Pose[Child].Equals(ChildInput),"non-reference root and child transforms survive post process");
        const auto& Route=Config.Routes[Config.Local];
        for(int32 Index=0;Index<Route.Materials.Num();++Index){
            auto* Material=Target->GetMaterial(Index);
            SP_REQUIRE(Material && Material->GetOutermost()->GetName()==Route.Materials[Index],"expected material on each original and custom slot before UI input");
        }
        return 0;
    };
    // Validate the actor before allowing the async widget load to finish.
    Update();
    SP_REQUIRE(!View(),"animation and materials can run while the UI request is outstanding");
    if(CheckBindings())return 1;
    for(const auto& Rule:Config.Routes[Config.Local].Visibility){
        const bool DefaultShown=!Rule.Value.ContainsByPredicate([](const auto& T){return T.Value>0;});
        SP_REQUIRE(Target->IsMaterialSectionShown(Rule.Key,0)==DefaultShown,"default section selection before first panel tick");
    }
    // An isolated commandlet has no frame pump. Drive streaming and latent
    // completion here, never in the generated runtime Blueprints.
    for(int i=0;i<48 && !View();++i){
        Update();
        if(!View()){
            FlushAsyncLoading();
            W->GetLatentActionManager().BeginFrame();
            W->GetLatentActionManager().ProcessLatentActions(nullptr,1.f/60.f);
        }
    }
    UClass* PanelClass=FindObject<UClass>(nullptr,*PanelPath);
    SP_REQUIRE(PanelClass && View() && View()->GetClass()==PanelClass,"soft panel request completed and mounted the expected widget");
    {
        SP_REQUIRE(View() && !PC->bShowMouseCursor,"silent controller starts without cursor on recent body");
        SP_REQUIRE(!PC->IsInputKeyDown(PanelKey),"no F8 input required at startup");
    }
    auto* UI=View();
    SP_REQUIRE(UI && UI->IsInViewport() && Overlay->GetChildren()->Num()==1,"animation mounted one widget in viewport");
    SP_REQUIRE(UI->GetOwningPlayer()==PC,"widget owning player");
    auto* TargetProp=FindFProperty<FObjectPropertyBase>(PanelClass,TEXT("TargetMesh"));
    SP_REQUIRE(TargetProp && TargetProp->GetObjectPropertyValue_InContainer(UI)==Target,"host passed mesh");
    Update();Update();
    SP_REQUIRE(View()==UI && Overlay->GetChildren()->Num()==1,"no duplicate on refresh");
    if(CheckBindings())return 1;
    TSharedPtr<SWidget> TestWidget=UI->TakeWidget();
    SP_REQUIRE(TestWidget.IsValid(),"Slate instance");
    UButton* Toggle=Cast<UButton>(UI->GetWidgetFromName(First.Button));
    UButton* Close=Cast<UButton>(UI->GetWidgetFromName(TEXT("ClosePanel")));
    UBorder* Border=Cast<UBorder>(UI->GetWidgetFromName(TEXT("CloakPanel")));
    UTextBlock* State=Cast<UTextBlock>(UI->GetWidgetFromName(First.Status));
    SP_REQUIRE(Toggle && Close && Border && State,"controls");
    SP_REQUIRE(Toggle->OnClicked.IsBound() && Close->OnClicked.IsBound(),"clicks bound");
    auto SetMods=[&](const FString& Key,bool Down){
        SimInput->SetTestKey(EKeys::LeftAlt,Down && SPHasMod(Key,TEXT("Alt")));
        SimInput->SetTestKey(EKeys::LeftControl,Down && SPHasMod(Key,TEXT("Ctrl")));
        SimInput->SetTestKey(EKeys::LeftShift,Down && SPHasMod(Key,TEXT("Shift")));
    };
    auto KeyInput=[&](const FString& Key,bool Down){SetMods(Key,Down);SimInput->SetTestKey(FKey(*SPPhysical(Key)),Down);};
    auto Step=[&](bool F7,bool F8){
        KeyInput(First.Key,false);KeyInput(Config.PanelKey,false);
        if(F7)KeyInput(First.Key,true);if(F8)KeyInput(Config.PanelKey,true);
        UI->Tick(FGeometry(),1.f/60.f);
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY F7=%d F8=%d UI=%d cursor=%d section9=%d label=%s"),F7,F8,Border->IsVisible(),PC->bShowMouseCursor,Target->IsMaterialSectionShown(Part,0),*State->GetText().ToString());
    };


    const bool Cold=FParse::Param(*Params,TEXT("ReadBack"));
    auto* DiskError=FindFProperty<FBoolProperty>(PanelClass,TEXT("bSPWriteError"));
    auto SpawnPreview=[&](AActor* Actor,USkeletalMesh* Asset,bool DisablePost){
        auto* Component=NewObject<USkeletalMeshComponent>(Actor);
        Component->SetDisablePostProcessBlueprint(DisablePost);
        Component->SetSkeletalMeshAsset(Asset);
        Component->SetAnimationMode(EAnimationMode::AnimationSingleNode);
        Actor->SetRootComponent(Component);
        Component->RegisterComponent();
        Component->SetLastRenderTime(W->GetTimeSeconds());
        if(DisablePost)Component->SetComponentTickEnabled(false);
        return Component;
    };
    auto TickPanel=[&](){UI->Tick(FGeometry(),1.f/60.f);};
    auto Finish=[&](){
        Target->UnregisterComponent();
        Player->ViewportClient=nullptr;
        Context.GameViewport=nullptr;
        TestWidget.Reset();
        PC->Player=nullptr;
        Player->PlayerController=nullptr;
        GEngine->DestroyWorldContext(W);
        W->DestroyWorld(false);
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY DONE"));
        return 0;
    };
    if(HasOutfits){
        #include "CheckOutfits.inl"
        #include "CheckPalette.inl"
        UI->RemoveFromParent();Still->UnregisterComponent();StillOwner->Destroy();
        return Finish();
    }
    Step(false,false);Update();
    SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor,"before any key F8 panel stays collapsed");
    SP_REQUIRE(DiskError && !DiskError->GetPropertyValue_InContainer(UI),"settings initialized without errors");
    if(!First.Palette()){
        auto* Intent=FindFProperty<FBoolProperty>(PanelClass,First.Hidden);
        SP_REQUIRE(Intent,"saved visibility intent");
        const bool Shown=!Intent->GetPropertyValue_InContainer(UI);
        auto* LateOwner=W->SpawnActor<APawn>();
        auto* Late=SpawnPreview(LateOwner,Mesh,true);
        for(int L=0;L<Late->GetNumLODs();++L)for(int Slot:First.Slots){
            Late->ShowMaterialSection(Slot,Slot,!Shown,L);
        }
        Late->ShowMaterialSection(0,0,false,0);
        for(int I=0;I<22;++I)TickPanel();
        for(int L=0;L<Late->GetNumLODs();++L)for(int Slot:First.Slots){
            SP_REQUIRE(Late->IsMaterialSectionShown(Slot,L)==Shown,"late non-ticking preview receives saved visibility while closed");
        }
        SP_REQUIRE(!Late->IsMaterialSectionShown(0,0) && !Border->IsVisible() && !PC->bShowMouseCursor,
                   "closed synchronization preserves native masks and cursor");
        Late->UnregisterComponent();LateOwner->Destroy();
        if(Config.Routes.Num()==1){
            auto* StandaloneOwner=W->SpawnActor<AActor>();
            auto* Standalone=SpawnPreview(StandaloneOwner,Mesh,true);
            for(int Slot:First.Slots)Standalone->ShowMaterialSection(Slot,Slot,!Shown,0);
            auto* NextScan=FindFProperty<FDoubleProperty>(PanelClass,TEXT("SPNextPartScan"));
            SP_REQUIRE(NextScan,"single part preview has a rate-limited scan");
            NextScan->SetPropertyValue_InContainer(UI,0.0);TickPanel();
            for(int Slot:First.Slots)SP_REQUIRE(Standalone->IsMaterialSectionShown(Slot,0)==Shown,
                "standalone detached preview without animation restored while closed");
            Standalone->UnregisterComponent();StandaloneOwner->Destroy();
        }
    }

    // Load an already-built sibling in this same world. Exercise its real host
    // and UI with two independent components, even if they share slot indices.
    if(Config.Local>0 && !Cold && !Config.ReuseHost){
        const auto& R=Config.Routes[0];const auto& Foreign=Config.FirstBinding(R);
        const auto& Path=R.Peers[0];
        auto* OtherMesh=LoadObject<USkeletalMesh>(nullptr,*(Path+TEXT(".")+FPackageName::GetShortName(Path)));
        SP_REQUIRE(OtherMesh && OtherMesh!=Mesh,"loaded other part family");
        auto* Actor=W->SpawnActor<AActor>();
        auto* Sibling=SpawnPreview(Actor,OtherMesh,false);
        auto TickSibling=[&](){Sibling->TickAnimation(1.f/60.f,false);Sibling->RefreshBoneTransforms();};
        auto* SiblingAnim=Sibling->GetPostProcessInstance();SP_REQUIRE(SiblingAnim,"independent part host");
        auto* SiblingHost=Cast<UAnimBlueprintGeneratedClass>(SiblingAnim->GetClass());
        SP_REQUIRE(SiblingHost && SiblingHost!=Host && SiblingHost->GetTargetSkeleton()==OtherMesh->GetSkeleton() &&
                   SiblingAnim->GetLinkedInputPoseNode(),"each route uses its own pose host");
        auto* ViewField=FindFProperty<FObjectPropertyBase>(SiblingAnim->GetClass(),TEXT("SPView"));
        SP_REQUIRE(ViewField,"other family has widget field");
        for(int K=0;K<48&&!ViewField->GetObjectPropertyValue_InContainer(SiblingAnim);++K)TickSibling();
        SP_REQUIRE(ViewField->GetObjectPropertyValue_InContainer(SiblingAnim)==UI && Overlay->GetChildren()->Num()==1,"both part hosts share one panel");
        TickPanel(); // consume the deferred mesh report
        auto* ExtraList=FindFProperty<FArrayProperty>(PanelClass,TEXT("SPPartTargets"));
        SP_REQUIRE(ExtraList,"panel tracks associations from other part hosts");
        FScriptArrayHelper Registered(ExtraList,ExtraList->ContainerPtrToValuePtr<void>(UI));
        auto* Element=CastField<FObjectPropertyBase>(ExtraList->Inner);
        SP_REQUIRE(Element,"registered peer array stores component references");
        bool Reported=false;
        for(int I=0;I<Registered.Num();++I){
            Reported|=Element->GetObjectPropertyValue(Registered.GetRawPtr(I))==Sibling;
        }
        SP_REQUIRE(Reported && TargetProp->GetObjectPropertyValue_InContainer(UI)==Target,
                   "ordinary actor host reports its mesh without changing panel owner");
        if(!Foreign.Palette()){
            auto* Button=CastChecked<UButton>(UI->GetWidgetFromName(Foreign.Button));
            auto* Intent=FindFProperty<FBoolProperty>(PanelClass,Foreign.Hidden);SP_REQUIRE(Intent,"other part visibility intent");
            const bool Was=Intent->GetPropertyValue_InContainer(UI);const bool LocalVisible=Target->IsMaterialSectionShown(Part,0);
            Button->OnClicked.Broadcast();Step(false,false);
            SP_REQUIRE(Sibling->IsMaterialSectionShown(Foreign.Slots[0],0)==Was && Target->IsMaterialSectionShown(Part,0)==LocalVisible,"other part button isolated from current mesh");
            Button->OnClicked.Broadcast();Step(false,false);
            SP_REQUIRE(Sibling->IsMaterialSectionShown(Foreign.Slots[0],0)!=Was,"restored other part independently");
        }
        Sibling->UnregisterComponent();Actor->Destroy();

        const auto* Color=Config.Bindings.FindByPredicate([](const FSPControl& C){return C.Route==0 && C.Palette();});
        auto* Visibility=Foreign.Palette()?nullptr:FindFProperty<FBoolProperty>(PanelClass,Foreign.Hidden);
        const bool WasHidden=Visibility && Visibility->GetPropertyValue_InContainer(UI);
        auto Click=[&](const FSPControl& C){
            CastChecked<UButton>(UI->GetWidgetFromName(C.Button))->OnClicked.Broadcast();
            TickPanel();
        };
        if(Visibility && !WasHidden)Click(Foreign);
        auto* Choice=Color?FindFProperty<FIntProperty>(PanelClass,Color->Hidden):nullptr;
        SP_REQUIRE(!Color || Choice,"foreign palette intent");
        const int OriginalChoice=Choice?Choice->GetPropertyValue_InContainer(UI):0;
        if(Choice && OriginalChoice==0)Click(*Color);
        const int Selected=Choice?Choice->GetPropertyValue_InContainer(UI):0;
        SP_REQUIRE(!Choice || Selected>0,"selected color while panel stays closed");
        auto MatchesPreview=[&](USkeletalMeshComponent* Component){
            if(Visibility){
                for(int L=0;L<Component->GetNumLODs();++L)for(int Slot:Foreign.Slots){
                    if(Component->IsMaterialSectionShown(Slot,L))return false;
                }
            }
            if(Color){
                for(int Slot:Color->Slots){
                    auto* MID=Cast<UMaterialInstanceDynamic>(Component->GetMaterial(Slot));
                    if(!MID)return false;
                    for(const auto& Parameter:Color->Parameters){
                        auto* Texture=MID->K2_GetTextureParameterValue(*Parameter);
                        if(!Texture || Texture->GetOutermost()->GetName()!=Color->Images[Selected])return false;
                    }
                }
            }
            return true;
        };
        auto* AttachedOwner=W->SpawnActor<AActor>();
        auto* Attached=SpawnPreview(AttachedOwner,OtherMesh,true);
        SP_REQUIRE(Attached->AttachToComponent(Target,FAttachmentTransformRules::KeepRelativeTransform),
                   "attached preview uses a separate ordinary actor");
        auto* Deadline=FindFProperty<FDoubleProperty>(PanelClass,TEXT("SPNextPartScan"));
        SP_REQUIRE(Deadline && Deadline->GetPropertyValue_InContainer(UI)>0.0,"ordinary actor scan is rate limited");
        for(int I=0;I<47;++I)TickPanel();
        SP_REQUIRE(MatchesPreview(Attached),"attachment discovery applies route state before a world scan");
        Attached->UnregisterComponent();AttachedOwner->Destroy();

        auto* DetachedOwner=W->SpawnActor<AActor>();
        auto* Detached=SpawnPreview(DetachedOwner,OtherMesh,true);
        SP_REQUIRE(!MatchesPreview(Detached),"detached non-ticking preview joins after initial restore");
        TArray<AActor*> Fillers;
        for(int I=0;I<400;++I)Fillers.Add(W->SpawnActor<AActor>());
        Deadline->SetPropertyValue_InContainer(UI,0.0);
        auto* ScanList=FindFProperty<FArrayProperty>(PanelClass,TEXT("SPPartActors"));
        SP_REQUIRE(ScanList,"detached part scan has independent scratch storage");
        FScriptArrayHelper Pending(ScanList,ScanList->ContainerPtrToValuePtr<void>(UI));
        TickPanel();
        SP_REQUIRE(Pending.Num()>0 && UI->IsInViewport(),"detached part scan is bounded and leaves the panel actor intact");
        for(int I=0;I<4 && Pending.Num()>0;++I)TickPanel();
        SP_REQUIRE(Pending.Num()==0 && MatchesPreview(Detached),"multiple batches find a detached part with its animation disabled");
        SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor && TargetProp->GetObjectPropertyValue_InContainer(UI)==Target,
                   "detached toggle and palette synchronize without opening or reparenting the panel");
        if(Visibility && !WasHidden)Click(Foreign);
        if(Choice)for(int I=0;I<Color->Images.Num() && Choice->GetPropertyValue_InContainer(UI)!=OriginalChoice;++I)Click(*Color);
        Detached->UnregisterComponent();DetachedOwner->Destroy();
        for(auto* Filler:Fillers)Filler->Destroy();
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY ROUTES DONE"));
    }
    #include "CheckPalette.inl"
    if(First.Palette()){
        Step(false,true);Step(false,false);
        SP_REQUIRE(Border->IsVisible() && PC->bShowMouseCursor,"texture-only panel opens");
        Close->OnClicked.Broadcast();Step(false,false);
        SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor,"texture-only panel closes");
        if(Cold){UE_LOG(LogTemp,Display,TEXT("SP_VERIFY COLD DONE"));}
        UI->RemoveFromParent();Still->UnregisterComponent();StillOwner->Destroy();
    }else{
    if(Cold){
        for(int L=0;L<Target->GetNumLODs();++L)SP_REQUIRE(!Target->IsMaterialSectionShown(Part,L),"second process restored OFF before F8");
        Step(false,true);Step(false,false);
        SP_REQUIRE(FVector2D(Border->GetRenderTransform().Translation).Equals(FVector2D(-35.,28.),0.01),"second process restored exact offset after F8");
        SP_REQUIRE(State->GetText().ToString()==TEXT("OFF"),"second process button reflects saved OFF");
        UE_LOG(LogTemp,Display,TEXT("SP_VERIFY COLD DONE"));
        Toggle->OnClicked.Broadcast();Step(false,false);Step(false,true);Step(false,false);
    }
    if(!Target->IsMaterialSectionShown(Part,0)){Step(true,false);Step(false,false);}
    auto* Pos=FindFProperty<FStructProperty>(PanelClass,TEXT("SPOffset"));
    *Pos->ContainerPtrToValuePtr<FVector2D>(UI)=FVector2D::ZeroVector;
    Step(false,true);
    SP_REQUIRE(Border->IsVisible() && PC->bShowMouseCursor,"F8 opens panel");
    Step(false,true);
    SP_REQUIRE(Border->IsVisible(),"F8 edge only");
    Step(false,false);
    SP_REQUIRE(Still->IsMaterialSectionShown(Part,0) && Still->GetMaterial(Part)==StillMat,"opening panel repairs non-ticking preview and follows its own material");
    auto* Stats=Cast<UTextBlock>(UI->GetWidgetFromName(TEXT("SPMetrics")));
    auto Count=[&](FName Key){auto* Prop=FindFProperty<FIntProperty>(PanelClass,Key);return Prop?Prop->GetPropertyValue_InContainer(UI):-1;};
    auto* Targets=FindFProperty<FArrayProperty>(PanelClass,TEXT("SPTargets"));
    SP_REQUIRE(Targets,"tracked target array exists");
    auto CacheSize=[&](){return FScriptArrayHelper(Targets,Targets->ContainerPtrToValuePtr<void>(UI)).Num();};
    SP_REQUIRE(Stats && !Stats->GetText().IsEmpty() && CacheSize()==2 && Count(TEXT("SPShown"))==2,"two tracked instances, active section count");
    UE_LOG(LogTemp,Display,TEXT("SP_VERIFY COUNTS %s"),*Stats->GetText().ToString());
    SP_REQUIRE(Stats->GetText().ToString().Contains(TEXT("LOD")),"predicted component LOD diagnostic");
    if(TestFive){Still->SetPredictedLODLevel(1);Step(false,false);
        SP_REQUIRE(Stats->GetText().ToString().Contains(Config.Mesh==Config.Peers[0]?TEXT("B1"):TEXT("S1")),"separate LOD1 preview readout");
        Still->ShowMaterialSection(Part,Part,false,1);Step(false,false);
        SP_REQUIRE(Still->IsMaterialSectionShown(Part,1) && Count(TEXT("SPFixed"))==1,"isolated LOD1 mask repair counter");}
    auto* Grip=Cast<UButton>(UI->GetWidgetFromName(TEXT("SPDragBar")));
    SP_REQUIRE(Grip && Grip->OnPressed.IsBound() && Grip->OnReleased.IsBound() && !UI->GetWidgetFromName(TEXT("CloakShortcutHint")),"draggable header, no persistent hint");
    auto* Moving=FindFProperty<FBoolProperty>(PanelClass,TEXT("bIsMovingPanel"));
    Grip->OnPressed.Broadcast();SP_REQUIRE(Moving && Moving->GetPropertyValue_InContainer(UI),"drag press");
    Step(false,false);
    auto* Prev=FindFProperty<FStructProperty>(PanelClass,TEXT("SPPrev"));
    SP_REQUIRE(Prev && Prev->Struct==TBaseStructure<FVector2D>::Get(),"drag vector");
    *Prev->ContainerPtrToValuePtr<FVector2D>(UI)-=FVector2D(-35.,28.);
    Step(false,false);
    SP_REQUIRE(Border->GetRenderTransform().Translation.Size()>1.f,"drag moves the rendered panel");
    Grip->OnReleased.Broadcast();SP_REQUIRE(!Moving->GetPropertyValue_InContainer(UI),"drag release");
    Step(false,false);
    const auto Dragged=FVector2D(Border->GetRenderTransform().Translation);
    auto* Saved=UGameplayStatics::LoadGameFromSlot(Config.SaveSlot(),0);
    SP_REQUIRE(Saved && Saved->GetClass()->GetName()==TEXT("BP_SPOptions_C") && !DiskError->GetPropertyValue_InContainer(UI),"real per-character save written after drag");
    auto* SavedPos=FindFProperty<FStructProperty>(Saved->GetClass(),TEXT("SavedOffset"));
    auto* SavedBit=FindFProperty<FBoolProperty>(Saved->GetClass(),First.SaveField);
    SP_REQUIRE(SavedPos && SavedBit && SavedPos->ContainerPtrToValuePtr<FVector2D>(Saved)->Equals(Dragged,0.01),"disk contains exact drag offset");
    TestWidget->SlatePrepass(1.f);
    auto* Drag=FindFProperty<FStructProperty>(PanelClass,TEXT("SPOffset"));
    SP_REQUIRE(Drag && Border->GetDesiredSize().Y>1,"panel has layout before viewport resize");
    *Drag->ContainerPtrToValuePtr<FVector2D>(UI)=FVector2D(-4000,3400);
    UI->Tick(FGeometry::MakeRoot(FVector2D(900,600),FSlateLayoutTransform()),1.f/60.f);
    auto Fitted=Border->GetRenderTransform().Translation;
    SP_REQUIRE(Fitted.X<0 && Fitted.X>=Border->GetDesiredSize().X+36-900-.01 && Fitted.Y<300 && Fitted.Y>0,"resize clamps panel within 900x600 local units");
    *Drag->ContainerPtrToValuePtr<FVector2D>(UI)=Dragged;
    Border->SetRenderTranslation(*Drag->ContainerPtrToValuePtr<FVector2D>(UI));Step(false,false);
    // Spawn a second independent presentation of the same mesh. A hidden custom
    // section and per-component material overrides simulate two possible preview changes.
    auto* PreviewOwner=W->SpawnActor<AActor>();
    auto* Preview=NewObject<USkeletalMeshComponent>(PreviewOwner);
    Preview->SetSkeletalMeshAsset(Mesh);Preview->SetAnimationMode(EAnimationMode::AnimationSingleNode);
    PreviewOwner->SetRootComponent(Preview);Preview->RegisterComponent();
    auto RefreshPreview=[&](){Preview->TickAnimation(1.f/60.f,false);Preview->RefreshBoneTransforms();};
    auto* PreviewAnim=Preview->GetPostProcessInstance();
    SP_REQUIRE(PreviewAnim && PreviewAnim!=Anim,"independent preview instance");
    auto* Parent=Config.Mirrors.FindByPredicate([&](const auto& Pair){return Pair.Key==Part;});
    SP_REQUIRE(Parent,"known source slot");
    auto* Override=Preview->CreateDynamicMaterialInstance(Parent->Value);
    SP_REQUIRE(Override,"preview received a dynamic material");
    for(int L=0;L<Preview->GetNumLODs();++L)Preview->ShowMaterialSection(Part,Part,false,L);
    RefreshPreview();RefreshPreview();
    SP_REQUIRE(ViewProp->GetObjectPropertyValue_InContainer(PreviewAnim)==UI && Overlay->GetChildren()->Num()==1,"preview reuses one panel without a key");
    SP_REQUIRE(Preview->GetMaterial(Part)==Override && Target->GetMaterial(Part)!=Override,"preview follows local material only");
    SP_REQUIRE(Preview->IsMaterialSectionShown(Part,0),"preview recovers hidden section at startup");
    for(const auto& C:Config.Controls){
        if(C.Palette()||C.Route!=Config.Local)continue;
        auto* B=Cast<UButton>(UI->GetWidgetFromName(C.Button));SP_REQUIRE(B && B->OnClicked.IsBound(),"control button bound");
        B->OnClicked.Broadcast();Step(false,false);RefreshPreview();
        for(int L=0;L<Still->GetNumLODs();++L)for(int K:C.Slots)SP_REQUIRE(!Still->IsMaterialSectionShown(K,L),"button controls non-ticking preview");
        const int LLast=Still->GetNumLODs()-1;
        Still->ShowMaterialSection(C.Slots[0],C.Slots[0],true,LLast);Step(false,false);
        SP_REQUIRE(!Still->IsMaterialSectionShown(C.Slots[0],LLast),"last LOD reset recovered independently");
        for(int L=0;L<Preview->GetNumLODs();++L)for(int K:C.Slots)SP_REQUIRE(!Preview->IsMaterialSectionShown(K,L),"preview button hides section");
        Preview->ShowMaterialSection(C.Slots[0],C.Slots[0],true,0);RefreshPreview();
        SP_REQUIRE(!Preview->IsMaterialSectionShown(C.Slots[0],0),"preview resists section reset");
        for(int L=0;L<Target->GetNumLODs();++L) for(int K=0;K<Mesh->GetMaterials().Num();K++){
            if(Target->IsMaterialSectionShown(K,L)==C.Slots.Contains(K))return 7;
        }
        KeyInput(C.Key,true);UI->Tick(FGeometry(),1.f/60.f);
        KeyInput(C.Key,false);UI->Tick(FGeometry(),1.f/60.f);
        RefreshPreview();
        for(int L=0;L<Still->GetNumLODs();++L)for(int K:C.Slots)SP_REQUIRE(Still->IsMaterialSectionShown(K,L),"hotkey restores non-ticking preview");
        for(int L=0;L<Preview->GetNumLODs();++L)for(int K:C.Slots)SP_REQUIRE(Preview->IsMaterialSectionShown(K,L),"preview hotkey restores section");
        for(int L=0;L<Target->GetNumLODs();++L)for(int K:C.Slots)SP_REQUIRE(Target->IsMaterialSectionShown(K,L),"per-control restore");
    }
    // A renamed asset retaining every original and added slot should work. A lookalike
    // with the wrong base layout must not qualify even if its new slot has the same name.
    if(TestFive){
        auto* Clone=DuplicateObject<USkeletalMesh>(Mesh,GetTransientPackage());
        FAssetCompilingManager::Get().FinishAllCompilation();
        auto* Dummy=W->SpawnActor<APawn>();auto* Copy=NewObject<USkeletalMeshComponent>(Dummy);
        Copy->SetDisablePostProcessBlueprint(true);Copy->SetSkeletalMeshAsset(Clone);Dummy->SetRootComponent(Copy);Copy->RegisterComponent();
        Copy->SetComponentTickEnabled(false);Copy->SetLastRenderTime(W->GetTimeSeconds());
        Toggle->OnClicked.Broadcast();Step(false,false);
        SP_REQUIRE(Count(TEXT("SPCopies"))==1 && !Copy->IsMaterialSectionShown(Part,0),"exact renamed preview duplicate receives OFF");
        Clone->GetMaterials()[0].MaterialSlotName=TEXT("Unrelated_Test_Slot");
        Toggle->OnClicked.Broadcast();Step(false,false);
        SP_REQUIRE(Count(TEXT("SPCopies"))==0 && !Copy->IsMaterialSectionShown(Part,0),"lookalike with incompatible original slot excluded");
        Copy->UnregisterComponent();Dummy->Destroy();
    }
    Preview->UnregisterComponent();PreviewOwner->Destroy();
    Still->UnregisterComponent();StillOwner->Destroy();
    Toggle->OnClicked.Broadcast();
    Step(false,false);
    SP_REQUIRE(!Target->IsMaterialSectionShown(Part,0) && State->GetText().ToString()==TEXT("OFF"),"button hides cloak");
    for(int l=0;l<Target->GetNumLODs();++l){
        SP_REQUIRE(!Target->IsMaterialSectionShown(Part,l),"cloak hidden on test LOD");
        for(int32 i=0;i<Part;++i)if(!Target->IsMaterialSectionShown(i,l))return 3;
    }
    Step(false,false);
    SP_REQUIRE(!Target->IsMaterialSectionShown(Part,0),"no repeated click");
    auto* ReadOff=UGameplayStatics::LoadGameFromSlot(Config.SaveSlot(),0);
    SP_REQUIRE(ReadOff && SavedBit->GetPropertyValue_InContainer(ReadOff),"button saved OFF");
    Close->OnClicked.Broadcast();
    Step(false,false);
    SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor,"close restores cursor");
    SP_REQUIRE(CacheSize()==0,"closed panel releases preview references");
    Step(true,false);
    SP_REQUIRE(Target->IsMaterialSectionShown(Part,0) && State->GetText().ToString()==TEXT("ON"),"F7 shows while closed");
    Step(true,false);
    SP_REQUIRE(Target->IsMaterialSectionShown(Part,0),"F7 edge only");
    auto* ReadOn=UGameplayStatics::LoadGameFromSlot(Config.SaveSlot(),0);
    SP_REQUIRE(ReadOn && !SavedBit->GetPropertyValue_InContainer(ReadOn),"F7 saved ON with collapsed panel");
    for(int l=0;l<Target->GetNumLODs();++l)SP_REQUIRE(Target->IsMaterialSectionShown(Part,l),"cloak restored on test LOD");
    Step(false,false);
    PC->bShowMouseCursor=true;
    Step(false,true);Step(false,false);Step(false,true);
    SP_REQUIRE(!Border->IsVisible() && PC->bShowMouseCursor,"F8 preserves prior cursor");
    Step(false,false);
    PC->bShowMouseCursor=false;
    Step(false,true);Step(false,false);
    SP_REQUIRE(Border->GetRenderTransform().Translation.Size()>1.,"reopen keeps dragged position");
    // The follower check also loads both actual imported meshes together. Swap the target
    // while keeping the widget open. No animation tick is available on the replacement.
    auto* OtherMesh=Mesh;
    if(Config.ReuseHost){
        auto& Asset=Config.Peers[0];
        OtherMesh=LoadObject<USkeletalMesh>(nullptr,*(Asset+TEXT(".")+FPackageName::GetShortName(Asset)));
        SP_REQUIRE(OtherMesh && OtherMesh!=Mesh && OtherMesh->GetPostProcessAnimBlueprint().Get()==Host,"both actual assets reference the same animation host");
    }
    auto* OtherOwner=W->SpawnActor<ASkeletalMeshActor>();
    auto* Other=OtherOwner->GetSkeletalMeshComponent();Other->SetDisablePostProcessBlueprint(true);
    Other->SetSkeletalMeshAsset(OtherMesh);Other->SetComponentTickEnabled(false);
    Other->ShowMaterialSection(Part,Part,false,0);Other->SetLastRenderTime(W->GetTimeSeconds());
    for(int T=0;T<50;++T)UI->Tick(FGeometry(),1.f/60.f);
    UE_LOG(LogTemp,Display,TEXT("SP_VERIFY LATE %s"),*Stats->GetText().ToString());
    SP_REQUIRE(CacheSize()==2 && Other->IsMaterialSectionShown(Part,0),"late skeletal actor discovered without input");
    if(Config.ReuseHost)SP_REQUIRE(Count(TEXT("SPBody"))==1 && Count(TEXT("SPAlt"))==1,"base and variant counted separately");
    Target->SetVisibility(false);Step(false,false);
    SP_REQUIRE(Border->IsVisible() && TargetProp->GetObjectPropertyValue_InContainer(UI)==Other && CacheSize()==1,"handoff to visible preview when original leaves");
    Toggle->OnClicked.Broadcast();Step(false,false);
    SP_REQUIRE(!Other->IsMaterialSectionShown(Part,0) && Count(TEXT("SPShown"))==0,"non-ticking replacement responds to button");
    Step(true,false);Step(false,false);
    SP_REQUIRE(Other->IsMaterialSectionShown(Part,0) && Count(TEXT("SPShown"))==1,"non-ticking replacement responds to hotkey");
    Other->SetHiddenInGame(true);Step(false,false);
    SP_REQUIRE(CacheSize()==0,"last hidden component releases cache");
    OtherOwner->Destroy();
    SP_REQUIRE(!Border->IsVisible() && !PC->bShowMouseCursor && !TargetProp->GetObjectPropertyValue_InContainer(UI),"cleanup when component hidden");
    SP_REQUIRE(UI->IsInViewport() && Overlay->GetChildren()->Num()==1,"temporary gap keeps a single collapsed controller");
    for(int Frame=0;Frame<210 && UI->IsInViewport();++Frame)TickPanel();
    SP_REQUIRE(!UI->IsInViewport() && Overlay->GetChildren()->Num()==0,"empty scene releases controller after bounded retries");
    {
        KeyInput(Config.PanelKey,true);Update();KeyInput(Config.PanelKey,false);
        SP_REQUIRE(Overlay->GetChildren()->Num()==0,"no panel with absent character");
        Target->SetVisibility(true);Update();
        KeyInput(First.Key,true);Update();
        auto* Second=View();
        SP_REQUIRE(Second && Second!=UI && Second->IsInViewport(),"F7 can reattach after visibility change");
        Second->Tick(FGeometry(),1.f/60.f);
        SP_REQUIRE(!Target->IsMaterialSectionShown(Part,0),"F7 first frame hides cloak");
        KeyInput(First.Key,false);Update();Second->Tick(FGeometry(),1.f/60.f);
        Second->RemoveFromParent();
        // A retained, visible-flag component is not sufficient to authorize the panel.
        Target->SetLastRenderTime(-100.f);
        for(int Frame=0;Frame<18 && (!View() || View()==Second);++Frame)Update();
        auto* Inactive=View();SP_REQUIRE(Inactive && Inactive!=Second,"silent bootstrap without a recent render or key");
        Target->ShowMaterialSection(Part,Part,true,0);
        Inactive->Tick(FGeometry(),1.f/60.f);
        auto* InactiveBorder=CastChecked<UBorder>(Inactive->GetWidgetFromName(TEXT("CloakPanel")));
        SP_REQUIRE(!Target->IsMaterialSectionShown(Part,0) && Inactive->IsInViewport() && !InactiveBorder->IsVisible() && !PC->bShowMouseCursor,"stale preview restores OFF before F8");
        KeyInput(Config.PanelKey,true);Inactive->Tick(FGeometry(),1.f/60.f);KeyInput(Config.PanelKey,false);Update();
        SP_REQUIRE(!InactiveBorder->IsVisible() && !PC->bShowMouseCursor,"stale visible copy alone cannot show panel");
        auto* StageActor=W->SpawnActor<AActor>();auto* Stage=NewObject<USkeletalMeshComponent>(StageActor);
        Stage->SetDisablePostProcessBlueprint(true);Stage->SetSkeletalMeshAsset(Mesh);StageActor->SetRootComponent(Stage);
        Stage->RegisterComponent();Stage->SetComponentTickEnabled(false);Stage->SetLastRenderTime(W->GetTimeSeconds());
        for(int i=0;i<430;++i)W->SpawnActor<AActor>();
        for(int Frame=0;Frame<32 && TargetProp->GetObjectPropertyValue_InContainer(Inactive)!=Stage;++Frame)Inactive->Tick(FGeometry(),1.f/60.f);
        SP_REQUIRE(TargetProp->GetObjectPropertyValue_InContainer(Inactive)==Stage && !Stage->IsMaterialSectionShown(Part,0) && !InactiveBorder->IsVisible() && !PC->bShowMouseCursor,"ordinary late preview restores without input after a gap");
        KeyInput(Config.PanelKey,true);Update();auto* StageUI=View();
        SP_REQUIRE(StageUI==Inactive,"reuse collapsed controller after handoff");
        StageUI->Tick(FGeometry(),1.f/60.f);KeyInput(Config.PanelKey,false);Update();
        for(int i=0;i<4 && StageUI->IsInViewport();++i)StageUI->Tick(FGeometry(),1.f/60.f);
        auto* StageBorder=Cast<UBorder>(StageUI->GetWidgetFromName(TEXT("CloakPanel")));
        SP_REQUIRE(StageUI->IsInViewport() && StageBorder && StageBorder->IsVisible() && TargetProp->GetObjectPropertyValue_InContainer(StageUI)==Stage,"ordinary actor with disabled animation found after foreground search");
        SP_REQUIRE(!Stage->IsMaterialSectionShown(Part,0) && FVector2D(StageBorder->GetRenderTransform().Translation).Equals(Dragged,0.01),"fresh widget restores OFF and position on ordinary preview");
        auto IsEmpty=[&](FName Name){auto* Arr=FindFProperty<FArrayProperty>(PanelClass,Name);return FScriptArrayHelper(Arr,Arr->ContainerPtrToValuePtr<void>(StageUI)).Num()==0;};
        SP_REQUIRE(IsEmpty(TEXT("SPStageActors")) && IsEmpty(TEXT("SPComponents")) && IsEmpty(TEXT("SPAttachments")),"bounded actor search releases scratch arrays");
        KeyInput(First.Key,true);StageUI->Tick(FGeometry(),1.f/60.f);KeyInput(First.Key,false);
        SP_REQUIRE(Stage->IsMaterialSectionShown(Part,0),"ordinary preview actor responds to F7");
        StageUI->Tick(FGeometry(),1.f/60.f);
        CastChecked<UButton>(StageUI->GetWidgetFromName(First.Button))->OnClicked.Broadcast();StageUI->Tick(FGeometry(),1.f/60.f);
        SP_REQUIRE(!Stage->IsMaterialSectionShown(Part,0),"ordinary preview button saves OFF again");
        auto* NewOwner=W->SpawnActor<AActor>();auto* NewBody=NewObject<USkeletalMeshComponent>(NewOwner);
        NewBody->SetDisablePostProcessBlueprint(true);NewBody->SetSkeletalMeshAsset(Mesh);NewOwner->SetRootComponent(NewBody);
        NewBody->RegisterComponent();NewBody->SetComponentTickEnabled(false);NewBody->SetLastRenderTime(W->GetTimeSeconds());
        for(int i=0;i<432;++i)W->SpawnActor<AActor>();
        StageActor->SetActorHiddenInGame(true);
        StageUI->Tick(FGeometry(),1.f/60.f);
        SP_REQUIRE(!StageBorder->IsVisible() && !PC->bShowMouseCursor && StageUI->IsInViewport(),"pending handoff hides panel and restores cursor");
        for(int i=0;i<5 && StageUI->IsInViewport();++i)StageUI->Tick(FGeometry(),1.f/60.f);
        SP_REQUIRE(StageUI->IsInViewport() && StageBorder->IsVisible() && TargetProp->GetObjectPropertyValue_InContainer(StageUI)==NewBody && !NewBody->IsMaterialSectionShown(Part,0),"handoff to late ordinary preview preserves OFF");
        NewOwner->SetActorHiddenInGame(true);Target->SetVisibility(false);
        for(int i=0;i<220 && StageUI->IsInViewport();++i)StageUI->Tick(FGeometry(),1.f/60.f);
        NewOwner->Destroy();

        SP_REQUIRE(!StageUI->IsInViewport() && !PC->bShowMouseCursor && IsEmpty(TEXT("SPTargets")),"owner hidden drops panel and cursor even with recent render");
        StageActor->Destroy();
    }
    }
    return Finish();
}





